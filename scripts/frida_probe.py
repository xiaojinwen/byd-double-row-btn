"""用 frida 观察快控 `_buildRow` 到底拿到了什么（frida 17 API）。"""
import time

import frida

PKG = "com.byd.aeri.caranywhere"

JS = r"""
let tries = 0;

function smi(v) { return (v & 1) === 0 ? (v / 2) : null; }

function install() {
  let mod = null;
  try { mod = Process.getModuleByName('libapp.so'); } catch (e) { mod = null; }
  if (!mod) {
    if (++tries > 600) { send({err: '等了 60s libapp.so 还没加载'}); return; }
    setTimeout(install, 100);
    return;
  }
  send({info: 'libapp base = ' + mod.base});

  Interceptor.attach(mod.base.add(0x1111590), {
    onEnter() {
      const c = this.context;
      send({hook: '_buildRow', columns: smi(c.x3), d0: c.d0, d1: c.d1, x2: c.x2.toString()});
    }
  });

  Interceptor.attach(mod.base.add(0x1111bdc), {
    onEnter() {
      const c = this.context;
      send({hook: 'mapEntry', key: smi(c.x1), raw: c.x1.toString()});
    }
  });

  Interceptor.attach(mod.base.add(0x111222c), {
    onEnter() {
      const c = this.context;
      send({hook: '_buildItem', d0: c.d0, d1: c.d1});
    }
  });

  send({info: 'hooks installed'});
}

install();
"""


def main() -> None:
    dev = frida.get_usb_device(timeout=10)
    pid = dev.spawn([PKG])
    print(f"spawned pid={pid}")
    session = dev.attach(pid)
    state = {"_buildRow": 0, "mapEntry": 0, "_buildItem": 0, "keys": [], "rows": 0}

    def on_message(msg, data):
        if msg["type"] != "send":
            print("[err]", msg)
            return
        p = msg["payload"]
        if "hook" not in p:
            print("[js]", p)
            return
        h = p["hook"]
        state[h] = state.get(h, 0) + 1
        if h == "_buildRow":
            state["rows"] += 1
            print(f"[_buildRow #{state['rows']}] columns={p['columns']} d0={p['d0']:.4f} d1={p['d1']:.2f}")
        elif h == "mapEntry":
            state["keys"].append(p["key"])
        elif h == "_buildItem" and state[h] <= 4:
            print(f"[_buildItem] d0={p['d0']:.4f} d1={p['d1']:.4f}")

    script = session.create_script(JS)
    script.on("message", on_message)
    script.load()
    dev.resume(pid)

    for _ in range(90):
        time.sleep(1)
        if state["rows"] >= 2:
            break
    time.sleep(2)

    print("\n=== 汇总 ===")
    print("_buildRow 次数 :", state["_buildRow"])
    print("mapEntry 次数  :", state["mapEntry"])
    print("_buildItem 次数:", state["_buildItem"])
    print("槽位 key 序列  :", state["keys"][:40])
    session.detach()


if __name__ == "__main__":
    main()
