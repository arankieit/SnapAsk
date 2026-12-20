"""Exercise reused askbar state with delayed responses, without an AI service."""
import time
from pathlib import Path

import webview


def main():
    page = Path(__file__).resolve().parents[1] / "webui/app/askbar.html"
    window = webview.create_window("SnapAsk askbar check", page.as_uri(), width=650, height=300,
                                   focus=False, x=-5000, y=-5000)
    passed = False

    def check():
        nonlocal passed
        js = window.evaluate_js
        try:
            assert window.events.loaded.wait(12)
            js("""window.pending = {};
                window.Snap.call = async (name) => {
                  if (['translate', 'ocr', 'ask'].includes(name))
                    return new Promise(resolve => { pending[name] = resolve; });
                  if (name === 'appearance') return {motion:true};
                };
                window.dispatchEvent(new Event('pywebviewready'));
                window.nextItem = text => __abSetState({mode:'text', text, can_ocr:true});
                nextItem('first')""")
            time.sleep(.35)
            js("document.getElementById('btnTranslate').click()")
            assert js("!!pending.translate")
            js("nextItem('second')")
            time.sleep(.3)
            js("document.getElementById('btnOcr').click()")
            assert js("!!pending.ocr")
            js("pending.translate({translation:'STALE'})")
            time.sleep(.15)
            assert js("!document.getElementById('panel').textContent.includes('STALE')"), "stale translation"
            assert js("document.getElementById('q').disabled"), "OCR interrupted"
            js("pending.ocr({text:'CURRENT'})")
            time.sleep(.15)
            assert js("document.getElementById('panel').textContent.includes('CURRENT')")
            js("document.getElementById('q').value='old';document.getElementById('btnAsk').click()")
            assert js("!!pending.ask")
            js("nextItem('third')")
            time.sleep(.3)
            js("document.getElementById('q').value='draft';pending.ask({ok:true})")
            time.sleep(.15)
            assert js("document.getElementById('q').value === 'draft'"), "new draft lost"
            js("document.getElementById('btnTranslate').click()")
            js("document.querySelector('#panel .panel-btn').click()")
            assert js("!document.getElementById('q').disabled"), "cancel kept input disabled"
            js("pending.translate({translation:'CANCELLED'})")
            time.sleep(.15)
            assert js("document.getElementById('panel').hidden"), "cancelled result reopened"
            js("document.getElementById('btnOcr').click();__abSetState(null)")
            js("pending.ocr({text:'CLOSED'})")
            time.sleep(.15)
            assert js("document.getElementById('panel').hidden && document.getElementById('q').disabled")
            passed = True
        finally:
            window.destroy()

    webview.start(check, gui="edgechromium", private_mode=True)
    if not passed:
        raise SystemExit(1)
    print("Askbar delayed-response checks passed")


if __name__ == "__main__":
    main()
