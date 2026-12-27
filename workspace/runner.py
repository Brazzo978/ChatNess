"""Minimal host supervisor for disposable Linux VMs. No network or chat database."""
import asyncio
import contextlib
import json
import os
import pwd
import socket
import struct
import sys
import time

MAX_FRAME=40*1024**2
SLOTS=asyncio.Semaphore(2)
NAMES=os.environ.get("WORKSPACE_PEERS", "").split()
def allowed(uid):
    # DynamicUser may be reallocated when a gateway worker restarts.
    if uid == 0:
        return True
    try:
        return pwd.getpwuid(uid).pw_name in NAMES
    except KeyError:
        return False


def command(debug=False):
    return [
        "/usr/bin/bwrap","--unshare-all","--new-session","--die-with-parent",
        "--clearenv","--setenv","PATH","/usr/bin:/bin","--setenv","LC_ALL","C",
        "--ro-bind","/usr","/usr","--symlink","usr/bin","/bin",
        "--symlink","usr/lib","/lib","--symlink","usr/lib64","/lib64",
        "--dev","/dev","--dev-bind","/dev/kvm","/dev/kvm",
        "--proc","/proc","--tmpfs","/tmp",
        "--ro-bind","/opt/strata-workspace/runtime","/runtime",
        "--","/usr/bin/qemu-system-x86_64","-no-user-config","-nodefaults",
        "-machine","pc,accel=kvm,usb=off,dump-guest-core=off",
        "-cpu","host,vmx=off,svm=off","-smp","2","-m","1536",
        "-display","none","-nic","none","-serial", "file:/proc/self/fd/2" if debug else "none",
        "-parallel","none","-monitor","none","-no-reboot",
        "-sandbox","on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny",
        "-kernel","/runtime/linux","-initrd","/runtime/init.gz",
        "-append","console=ttyS0 panic=-1 reboot=t random.trust_cpu=on strata_guest=1" + (" strata_debug=1" if debug else " quiet"),
        "-drive","if=none,file=/runtime/root.ext4,format=raw,readonly=on,id=base",
        "-device","virtio-blk-pci,drive=base",
        "-chardev","stdio,id=channel,signal=off",
        "-device","virtio-serial-pci",
        "-device","virtserialport,chardev=channel,name=org.strata.workspace",
        "-object","rng-builtin,id=rng0","-device","virtio-rng-pci,rng=rng0"
    ]


async def receive(reader,limit=MAX_FRAME):
    n,=struct.unpack(">I",await reader.readexactly(4))
    if not 0<n<=limit:
        raise ValueError("Invalid frame")
    obj=json.loads(await reader.readexactly(n))
    if type(obj) is not dict:
        raise ValueError("Invalid message")
    return obj


async def send(writer,obj):
    data=json.dumps(obj,ensure_ascii=False,separators=(",",":")).encode()
    if len(data)>MAX_FRAME:
        raise ValueError("Invalid frame")
    writer.write(struct.pack(">I",len(data)))
    writer.write(data)
    await writer.drain()


async def boot(request,reply,debug=False):
    """The guest can only send a result or ask the gateway for another public input."""
    render=request.get("mode")=="render"
    if render:
        valid = {"mode","url","html"} | ({"actions"} if request.get("actions") is True else set())
        if set(request)!=valid or not isinstance(request.get("html"),str):
            raise ValueError
    elif set(request)-{"mode","code","files","sources"} or not isinstance(request.get("code"),str):
        raise ValueError
    start=time.monotonic()
    proc=await asyncio.create_subprocess_exec(*command(debug),
            stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,
            stderr=None if debug else asyncio.subprocess.DEVNULL,limit=256*1024)
    try:
        async with asyncio.timeout(12):
            ready=await receive(proc.stdout,1024)
        if ready!={"kind":"ready","protocol":1}:
            raise ValueError
        elapsed=round((time.monotonic()-start)*1000)
        if debug:
            print("ready_ms",elapsed,file=sys.stderr,flush=True)
        await send(proc.stdin,request)
        for _ in range(42 if render else 14):
            msg=await receive(proc.stdout,4*1024**2 if render else MAX_FRAME)
            if msg.get("kind")=="result":
                msg["boot_ms"]=elapsed
                return msg
            if msg.get("kind") not in (("resource","offline") if render else ("fetch",)):
                raise ValueError
            # Only the gateway can authorize and perform network reads.
            response=await reply(msg)
            await send(proc.stdin,response)
        raise ValueError
    finally:
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
        # Do not let a full stdout pipe keep the exited subprocess transport alive.
        with contextlib.suppress(Exception):
            async with asyncio.timeout(4):
                while await proc.stdout.read(65536):
                    pass
                await proc.wait()


async def supervise(reader,writer,request):
    incoming=asyncio.Queue(1)
    async def watch():
        while True:
            msg=await receive(reader,10*1024**2)
            incoming.put_nowait(msg)

    async def exchange(msg):
        await send(writer,msg)
        return await incoming.get()

    async def execute():
        async with asyncio.timeout(25):
            await SLOTS.acquire()
        try:
            async with asyncio.timeout(28 if request.get("mode")=="render" else 115):
                return await boot(request,exchange)
        finally:
            SLOTS.release()

    listener=asyncio.create_task(watch())
    vm=asyncio.create_task(execute())
    try:
        done,_=await asyncio.wait((vm,listener),return_when=asyncio.FIRST_COMPLETED)
        if listener in done:
            listener.result()
            return
        await send(writer,vm.result())
    finally:
        for task in (listener,vm):
            task.cancel()
        await asyncio.gather(listener,vm,return_exceptions=True)


ACTIVE=0


async def client(reader,writer):
    global ACTIVE
    ACTIVE+=1
    try:
        _,uid,_=struct.unpack("3i",writer.get_extra_info("socket").getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
        if not allowed(uid):
            return
        if ACTIVE>8:
            await send(writer,{"kind":"error","code":"busy"})
            return
        async with asyncio.timeout(150):
            async with asyncio.timeout(10):
                request=await receive(reader)
            if request=={"mode":"ping"}:
                await send(writer,{"kind":"ready","protocol":1})
                return
            await supervise(reader,writer,request)
    except (asyncio.IncompleteReadError,ConnectionError):
        # A detached browser never owns this channel. Only the gateway can stop it.
        with contextlib.suppress(Exception):
            await send(writer,{"kind":"error","code":"unavailable"})
    except Exception as exc:
        # Logs must not contain requests, URLs, source code, stderr or output.
        print("workspace:",type(exc).__name__,file=sys.stderr,flush=True)
        with contextlib.suppress(Exception):
            await send(writer,{"kind":"error","code":"timeout" if isinstance(exc,TimeoutError) else "unavailable"})
    finally:
        ACTIVE-=1
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()


async def main():
    if os.environ.get("LISTEN_PID")!=str(os.getpid()) or os.environ.get("LISTEN_FDS")!="1":
        raise RuntimeError("Requires systemd socket activation")
    sock=socket.socket(fileno=3)
    if sock.family!=socket.AF_UNIX:
        raise RuntimeError("A local socket is required")
    async with await asyncio.start_unix_server(client,sock=sock) as server:
        await server.serve_forever()


if __name__=="__main__":
    asyncio.run(main())
