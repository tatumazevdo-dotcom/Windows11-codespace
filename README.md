Plain Windows 11 on a GitHub Codespace (no AI).

1. Put .devcontainer/, docker-compose.yml, oem/ and padbridge/ in the root of your repo.
2. On GitHub: Code > Codespaces > ... > Rebuild container (or make a new 4-core codespace).
3. First boot downloads and installs Windows automatically (about 10-20 min).
   Watch it in the Ports tab > port 8080 "Windows + Controller" (or 8006, the plain screen).
4. Every time the codespace wakes up, Windows starts again by itself.

Windows lives in /tmp/windows, so it installs fresh each time the codespace restarts.
If it won't start: in the terminal run  docker logs windows  and send the last lines.
Note: free Codespaces hours run out faster on 4 cores; stop the codespace when you're done.

## Play with a controller from your phone

Built for an Xbox Series X|S controller paired over Bluetooth to an Android phone,
using Chrome. The button mapping was tested against that controller's layout
(Chrome's "standard" layout, with a fallback for controllers that report a raw one).
Windows sees it as a normal Xbox 360 controller.

1. Start the codespace (github.com > your repo > Code > Codespaces).
2. In Chrome on the phone, open the 8080 address:
   https://<your-codespace-name>-8080.app.github.dev
   (Ports tab > "Windows + Controller" > globe icon gives you the exact link.)
3. Press any button on the controller. The badge in the top-right corner turns green:
   "Controller: connected".
4. Play.

- Expect a little lag: the controller goes phone > GitHub > codespace > Windows.
- First-time setup is automatic: the controller software installs itself during
  the Windows install, so the badge says "waiting for Windows" until Windows is ready.
- Keep the Chrome tab in front; Chrome only reads the controller on the visible tab.
- The Share button does nothing (Xbox 360 controllers don't have one).
