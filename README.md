Plain Windows 11 on a GitHub Codespace (no AI).

1. Put .devcontainer/ and docker-compose.yml in the root of your repo (replace the Build 005 files).
2. On GitHub: Code > Codespaces > ... > Rebuild container (or make a new 4-core codespace).
3. First boot downloads and installs Windows automatically (about 10-20 min).
   Watch it in the Ports tab > port 8006 (globe icon).
4. Every time the codespace wakes up, Windows starts again by itself.

Your Windows disk lives in the ./windows folder, so rebuilding keeps it.
If it won't start: in the terminal run  docker logs windows  and send the last lines.
Note: free Codespaces hours run out faster on 4 cores; stop the codespace when you're done.
