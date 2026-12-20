"""WebView2 checks using only synthetic data and a local mock bridge."""
import time
from pathlib import Path

import webview


class Api:
    def appearance(self):
        return {"motion": True, "theme": "light"}

    def init(self):
        return {"doc": "word word $x+y$\n\n| A | B |\n|---|---|\n| 3 | 5 |\n\n~~~python\nprint(5)\n~~~\n\n", "page": "look",
                "cfg": {"ask_presets": ["saved"], "api_base": "https://example.invalid"},
                "hotkey_roles": [["hotkey", "capture"]],
                "records": [{"question": "long " * 600, "answer": "one"},
                            {"question": "favorite", "fav": True, "answer": "two"},
                            {"question": "third", "answer": "three"}]}


def main():
    root = Path(__file__).resolve().parents[1] / "webui/app"
    windows = {name: webview.create_window(name, (root / (name + ".html")).as_uri(), js_api=Api(),
               width=width, height=460, focus=False, x=-5000, y=-5000)
               for name, width in (("result", 640), ("settings", 390), ("history", 720))}
    failures = []
    done = False

    def check():
        nonlocal done
        try:
            for window in windows.values():
                assert window.events.loaded.wait(15)
            time.sleep(.7)
            for window in windows.values():
                window.evaluate_js("window.byId=id=>document.getElementById(id);window.api=pywebview.api")

            def expect(name, expr):
                if not js(expr):
                    failures.append(name)

            js = windows["result"].evaluate_js
            expect("math", "!!document.querySelector('.katex')")
            expect("table", "!!document.querySelector('.data-grid table')")
            expect("code", "!!document.querySelector('.snippet .gutter')")
            expect("multiline", "byId('input').tagName==='TEXTAREA'")
            js("""window.sent=0;api.send=()=>new Promise(r=>{sent++;window.finish=r});
                  byId('input').value='first';byId('btnSend').click();byId('btnSend').click();
                  byId('input').value='second';finish({ok:true})""")
            time.sleep(.1)
            expect("duplicate send", "sent===1")
            expect("lost draft", "byId('input').value==='second'")
            js("""window.confirmed=0;api.send=async(q,quote,force)=>{
                if(!force)return {confirm:{hits:['test']}};
                confirmed++;return {ok:true}};
                byId('btnSend').click()""")
            time.sleep(.12)
            expect("confirmation missing", "!byId('modalScrim').hidden && byId('window').inert")
            js("byId('modalCancel').click()")
            expect("cancel lost draft", "byId('input').value==='second' && !byId('window').inert")
            js("byId('btnSend').click()")
            time.sleep(.12)
            js("byId('modalOk').click()")
            time.sleep(.12)
            expect("confirmation failed", "confirmed===1 && byId('input').value===''")
            js("""api.copy_text=async()=>false;byId('btnCopyAll').click()""")
            time.sleep(.1)
            expect("false copy success", "byId('toast').classList.contains('error')")
            js("""document.dispatchEvent(new KeyboardEvent('keydown',{key:'f',ctrlKey:true}));
                  byId('findInput').value='word';byId('findInput').dispatchEvent(new Event('input'));
                  byId('findNext').click();__rsDelta(' word')""")
            time.sleep(.25)
            expect("lost search position", "byId('findCount').textContent==='2/3'")
            js = windows["history"].evaluate_js
            expect("favorite order", "byId('detailAnswer').textContent==='two'")
            js("document.querySelectorAll('.item')[1].click()")
            expect("clipped answer", "byId('detailAnswer').clientHeight>60")
            js("""window.deleted=0;api.remove=()=>{deleted++;return new Promise(r=>window.removed=r)};
                  byId('btnDelete').click();byId('btnDelete').click()""")
            expect("duplicate delete", "deleted===1")
            js("removed({ok:true,records:[{question:'fav',fav:true},{question:'third',answer:'three'}]})")
            time.sleep(.12)
            expect("next item after delete", "byId('detailAnswer').textContent==='three' && !byId('btnDelete').disabled")
            js = windows["settings"].evaluate_js
            js("""window.saved=0;api.update=async p=>{saved++;return {ok:true,state:await api.init()}};
                  window.preset=()=>document.querySelector('#presetRows input');
                  byId('apiBase').value='draft';document.querySelector('#hotkeyRows input').value='alt+a';preset().value='draft';preset().dispatchEvent(new Event('input',{bubbles:true}));
                  byId('motionSwitch').click()""")
            time.sleep(.3)
            expect("lost preset", "preset().value==='draft'")
            expect("lost settings", "byId('apiBase').value==='draft' && document.querySelector('#hotkeyRows input').value==='alt+a'")
            js("preset().value='';byId('btnSavePresets').click()")
            time.sleep(.1)
            expect("empty preset saved", "saved===1")
            done = True
        finally:
            for window in windows.values():
                window.destroy()

    webview.start(check, gui="edgechromium", private_mode=True)
    if failures or not done:
        raise SystemExit("Failed: " + ", ".join(failures))
    print("WebView2 frontend checks passed")


if __name__ == "__main__":
    main()
