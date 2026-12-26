"""attach 到远程 frida（改名 + 8899 端口），hook 快控相关函数。"""
import sys
import time

import frida

JS = r"""
function smi(v) { return (v & 1) === 0 ? (v / 2) : null; }
let mod = null;
try { mod = Process.getModuleByName('libapp.so'); } catch (e) { mod = null; }
if (!mod) { send({err: 'libapp.so 未加载'}); }
else {
  send({info: 'base=' + mod.base});
  Interceptor.attach(mod.base.add(0x1111590), {
    onEnter() { const c = this.context; send({hook: 'buildRow', columns: smi(c.x3), d0: c.d0, d1: c.d1}); }
  });
  Interceptor.attach(mod.base.add(0x1111bdc), {
    onEnter() { const c = this.context; send({hook: 'mapEntry', key: smi(c.x1)}); }
  });
  send({info: 'hooks ok'});
}
"""


def main() -> None:
    seconds = int(sys.argv[1]) if len(sys.argv) > 1 else 45
    pid = int(sys.argv[2])
    dev = frida.get_device_manager().add_remote_device("127.0.0.1:8899")
    print("attach", pid, flush=True)
    session = dev.attach(pid)
    rows, keys = [], []

    def on_message(msg, data):
        if msg["type"] != "send":
            print("[err]", msg.get("description", msg), flush=True)
            return
        p = msg["payload"]
        if "hook" not in p:
            print("[js]", p, flush=True)
            return
        if p["hook"] == "buildRow":
            rows.append((p["columns"], round(p["d0"], 3), round(p["d1"], 3)))
            print(f"[buildRow] columns={p['columns']} d0={p['d0']:.3f} d1={p['d1']:.3f}", flush=True)
        else:
            keys.append(p["key"])

    script = session.create_script(JS)
    script.on("message", on_message)
    script.load()
    t0 = time.time()
    while time.time() - t0 < seconds:
        time.sleep(1)
        if len(rows) >= 3:
            break
    print("\n=== 汇总 ===", flush=True)
    print("buildRow :", rows, flush=True)
    print("map key  :", keys[:40], flush=True)
    session.detach()


if __name__ == "__main__":
    main()
