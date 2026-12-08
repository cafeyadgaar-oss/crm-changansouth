"""Run the CRM on this computer for testing.

    python run_desktop.py            -> only this computer   (http://127.0.0.1:5000)
    python run_desktop.py --lan      -> other PCs in the showroom can open it too

Code changes are picked up automatically: save a file and refresh the browser.
"""
import os
import socket
import sys
import threading
import webbrowser

from crm.app import create_app

PORT = int(os.environ.get("CRM_PORT", "5000"))
lan = "--lan" in sys.argv
host = "0.0.0.0" if lan else "127.0.0.1"
app = create_app()

if __name__ == "__main__":
    if os.environ.get("WERKZEUG_RUN_MAIN") != "true":  # print/open once, not again on each code reload
        url = f"http://127.0.0.1:{PORT}"
        print("\n  CS-CRM is running.  Open:", url)
        if lan:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.connect(("8.8.8.8", 80))
                print(f"  Other computers on the same network: http://{s.getsockname()[0]}:{PORT}")
                s.close()
            except OSError:
                pass
        print("  Keep this window open while you use the CRM. Close it to stop.\n")
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    # debug=False keeps the interactive debugger off; use_reloader restarts on code edits
    app.run(host=host, port=PORT, debug=False, use_reloader=True)
