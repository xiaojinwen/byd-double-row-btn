"""attach 到指定 pid，hook 快控相关函数。用法: python frida_attach.py <秒数> <pid>"""
import sys
import time

import frida

JS = r"""
function smi(v) { return (v & 1) === 0 ? (v / 2) : null; }

let mod = null;
try { mod = Process.getModuleByName('libapp.so'); } catch (e) { mod = null; }
if (!mod) { send({err: 'libapp.so 未加载', mods: Process.enumerateModules().slice(0,5).map(m=>m.name)}); }
else {
  send({info: 'base=' + mod.base});

  Interceptor.attach(mod.base.add(0x1111590), {
    onEnter() {
      const c = this.context;
      send({hook: 'buildRow', columns: smi(c.x3), d0: c.d0, d1: c.d1});
    }
  });

  Interceptor.attach(mod.base.add(0x1111bdc), {
    onEnter() {
      const c = this.context;
      send({hook: 'mapEntry', key: smi(c.x1)});
    }
  });

  send({info: 'hooks ok'});
}
"""


def main() -> None:
    seconds = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    pid = int(sys.argv[2])
    dev = frida.get_usb_device(timeout=10)
    print("attach pid", pid)
    session = dev.attach(pid)
    state = {"buildRow": [], "mapEntry": []}

    def on_message(msg, data):
        if msg["type"] != "send":
            print("[err]", msg.get("description", msg))
            return
        p = msg["payload"]
        if "hook" not in p:
            print("[js]", p)
            return
        if p["hook"] == "buildRow":
            state["buildRow"].append((p["columns"], round(p["d0"], 3), round(p["d1"], 3)))
            print(f"[buildRow] columns={p['columns']} d0={p['d0']:.3f} d1={p['d1']:.3f}")
        else:
            state["mapEntry"].append(p["key"])

    script = session.create_script(JS)
    script.on("message", on_message)
    script.load()

    t0 = time.time()
    while time.time() - t0 < seconds:
        time.sleep(1)
        if len(state["buildRow"]) >= 2:
            break

    print("\n=== 汇总 ===")
    print("buildRow :", state["buildRow"])
    print("map key  :", state["mapEntry"][:40])
    session.detach()


if __name__ == "__main__":
    main()
