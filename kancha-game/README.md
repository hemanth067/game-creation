# Kancha — The Marble Game

This folder contains the Kancha browser game.

## Files
- `index.html` — game interface and browser-side game logic
- `app.py` — Flask API and Socket.IO server
- `requirements.txt` — Python dependencies

## Run locally on Windows

1. Open PowerShell or the VS Code terminal.
2. Change to this folder (adjust the path if your repository is in a different location):

   ```powershell
   cd "path\to\game-creation\kancha-game"
   ```

3. Install the dependencies:

   ```powershell
   python -m pip install -r requirements.txt
   ```

4. Start the server:

   ```powershell
   python app.py
   ```

5. Keep the terminal open and visit **http://127.0.0.1:5000** in Chrome.

## Game modes
- 1 player vs computer
- 2 players on the same device
- 2 players online using a room code

For online play across the internet, deploy the Flask-SocketIO server to a host that supports WebSockets and use its public HTTPS address. The local address above works only on the computer running the server.
