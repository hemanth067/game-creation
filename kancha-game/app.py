
from flask import Flask, jsonify, request, send_from_directory
from flask_socketio import SocketIO, join_room
from uuid import uuid4
from datetime import datetime, timezone
from threading import Lock
import secrets
import string

app = Flask(__name__)
app.config["SECRET_KEY"] = secrets.token_hex(32)

socketio = SocketIO(
    app,
    cors_allowed_origins="*",
    async_mode="threading"
)

games = {}
leaderboard = []
rooms = {}

lock = Lock()

TOTAL_MARBLES = 13
MAX_ONLINE_PLAYERS = 2


def get_game(game_id):
    return games.get(game_id)


def make_room_code():
    alphabet = string.ascii_uppercase + string.digits

    while True:
        code = "".join(
            secrets.choice(alphabet) for _ in range(6)
        )

        if code not in rooms:
            return code


def public_room(room):
    return {
        "room_code": room["room_code"],
        "status": room["status"],
        "players": [
            {
                "name": player["name"],
                "score": player.get("score", 0)
            }
            for player in room["players"]
        ]
    }


def find_room_for_sid(sid):
    for room in rooms.values():
        for index, player in enumerate(room["players"]):
            if player["sid"] == sid:
                return room, index

    return None, None


def clean_state(state):
    if not isinstance(state, dict):
        return None

    targets = state.get("targets")
    shooter = state.get("shooter")

    if not isinstance(targets, list):
        return None

    if len(targets) > TOTAL_MARBLES:
        return None

    if not isinstance(shooter, dict):
        return None

    allowed_keys = {
        "x", "y", "vx", "vy", "r",
        "color", "owner", "active"
    }

    def marble_ok(marble):
        if not isinstance(marble, dict):
            return False

        if not allowed_keys.issubset(marble.keys()):
            return False

        try:
            return all(
                abs(float(marble[key])) < 100000
                for key in ("x", "y", "vx", "vy", "r")
            )
        except (TypeError, ValueError):
            return False

    if not all(marble_ok(m) for m in targets):
        return None

    if not marble_ok(shooter):
        return None

    turn = state.get("turn")

    if turn not in ("player1", "player2"):
        return None

    try:
        player_score = int(state.get("playerScore", 0))
        computer_score = int(state.get("computerScore", 0))
        shot_count = int(state.get("shotCount", 0))
    except (TypeError, ValueError):
        return None

    return {
        "targets": [
            {key: marble[key] for key in allowed_keys}
            for marble in targets
        ],
        "shooter": {
            key: shooter[key] for key in allowed_keys
        },
        "playerScore": max(
            0, min(player_score, TOTAL_MARBLES)
        ),
        "computerScore": max(
            0, min(computer_score, TOTAL_MARBLES)
        ),
        "turn": turn,
        "moving": bool(state.get("moving", False)),
        "gameOver": bool(state.get("gameOver", False)),
        "shotCount": max(0, shot_count)
    }


# ---------------- WEB PAGE ----------------

@app.route("/")
def home():
    return send_from_directory(".", "index.html")


# ---------------- OFFLINE GAME API ----------------

@app.post("/api/new-game")
def new_game():
    game_id = str(uuid4())

    game = {
        "id": game_id,
        "player_score": 0,
        "computer_score": 0,
        "remaining_marbles": TOTAL_MARBLES,
        "status": "playing",
        "created_at": datetime.now(timezone.utc).isoformat()
    }

    with lock:
        games[game_id] = game

    return jsonify(game), 201


@app.get("/api/game/<game_id>")
def get_game_status(game_id):
    with lock:
        game = get_game(game_id)

        if game is None:
            return jsonify({"error": "Game not found"}), 404

        return jsonify(game)


@app.post("/api/score")
def record_score():
    data = request.get_json(silent=True) or {}

    game_id = data.get("game_id")
    player = data.get("player")

    if player not in ("player", "computer"):
        return jsonify({"error": "Invalid player"}), 400

    with lock:
        game = get_game(game_id)

        if game is None:
            return jsonify({"error": "Game not found"}), 404

        if game["status"] != "playing":
            return jsonify({"error": "Game is finished"}), 409

        if game["remaining_marbles"] <= 0:
            return jsonify({"error": "No marbles remaining"}), 409

        if player == "player":
            game["player_score"] += 1
        else:
            game["computer_score"] += 1

        game["remaining_marbles"] -= 1

        return jsonify(game)


@app.post("/api/finish-game")
def finish_game():
    data = request.get_json(silent=True) or {}
    game_id = data.get("game_id")

    with lock:
        game = get_game(game_id)

        if game is None:
            return jsonify({"error": "Game not found"}), 404

        if game["status"] == "finished":
            return jsonify(game)

        game["status"] = "finished"

        if game["player_score"] > game["computer_score"]:
            game["winner"] = "player"

        elif game["computer_score"] > game["player_score"]:
            game["winner"] = "computer"

        else:
            game["winner"] = "draw"

        leaderboard.append({
            "game_id": game["id"],
            "player_score": game["player_score"],
            "computer_score": game["computer_score"],
            "winner": game["winner"],
            "finished_at": datetime.now(timezone.utc).isoformat()
        })

        return jsonify(game)


@app.get("/api/leaderboard")
def get_leaderboard():
    with lock:
        results = sorted(
            leaderboard,
            key=lambda item: item["player_score"],
            reverse=True
        )

        return jsonify(results[:10])


# ---------------- ONLINE GAME ----------------

@socketio.on("create_online_room")
def create_online_room(data):
    data = data or {}

    name = str(data.get("name", "")).strip()[:20]

    if not name:
        return {
            "ok": False,
            "error": "Enter your player name."
        }

    code = make_room_code()

    room = {
        "room_code": code,
        "status": "waiting",
        "players": [
            {
                "sid": request.sid,
                "name": name,
                "score": 0
            }
        ],
        "turn_index": 0,
        "last_state": None
    }

    rooms[code] = room

    join_room(code)

    return {
        "ok": True,
        "room": public_room(room),
        "player_id": request.sid
    }


@socketio.on("join_online_room")
def join_online_room(data):
    data = data or {}

    name = str(data.get("name", "")).strip()[:20]
    code = str(data.get("room_code", "")).strip().upper()

    if not name or not code:
        return {
            "ok": False,
            "error": "Enter your name and room code."
        }

    room = rooms.get(code)

    if room is None:
        return {
            "ok": False,
            "error": "Room not found. Check the code."
        }

    if any(p["sid"] == request.sid for p in room["players"]):
        return {
            "ok": False,
            "error": "You are already in this room."
        }

    if len(room["players"]) >= MAX_ONLINE_PLAYERS:
        return {
            "ok": False,
            "error": "This room already has two players."
        }

    room["players"].append({
        "sid": request.sid,
        "name": name,
        "score": 0
    })

    room["status"] = "playing"
    room["turn_index"] = 0

    join_room(code)

    socketio.emit(
        "room_update",
        public_room(room),
        to=code
    )

    for index, player in enumerate(room["players"]):
        socketio.emit(
            "online_game_started",
            {
                "room_code": code,
                "player_index": index
            },
            to=player["sid"]
        )

    return {
        "ok": True,
        "room": public_room(room),
        "player_id": request.sid
    }


@socketio.on("online_shot_request")
def online_shot_request(data):
    data = data or {}

    code = str(data.get("room_code", "")).upper()
    room = rooms.get(code)

    if not room or room["status"] != "playing":
        return {
            "ok": False,
            "error": "Online game is not ready."
        }

    active_index = room["turn_index"]

    if (
        active_index >= len(room["players"])
        or room["players"][active_index]["sid"] != request.sid
    ):
        return {
            "ok": False,
            "error": "It is not your turn."
        }

    try:
        vx = float(data.get("vx"))
        vy = float(data.get("vy"))

    except (TypeError, ValueError):
        return {
            "ok": False,
            "error": "Invalid shot."
        }

    if abs(vx) > 20 or abs(vy) > 20 or (vx == 0 and vy == 0):
        return {
            "ok": False,
            "error": "Shot power is outside the allowed range."
        }

    host_sid = room["players"][0]["sid"]

    socketio.emit(
        "online_shot",
        {"vx": vx, "vy": vy},
        to=host_sid
    )

    return {"ok": True}


@socketio.on("online_state")
def online_state(data):
    data = data or {}

    code = str(data.get("room_code", "")).upper()
    room = rooms.get(code)

    if (
        not room
        or not room["players"]
        or room["players"][0]["sid"] != request.sid
    ):
        return

    state = clean_state(data.get("state"))

    if state is None:
        return

    room["last_state"] = state

    room["players"][0]["score"] = state["playerScore"]

    if len(room["players"]) > 1:
        room["players"][1]["score"] = state["computerScore"]

    socketio.emit(
        "online_state",
        {"state": state},
        to=code,
        include_self=False
    )

    socketio.emit(
        "room_update",
        public_room(room),
        to=code
    )


@socketio.on("online_turn_complete")
def online_turn_complete(data):
    data = data or {}

    code = str(data.get("room_code", "")).upper()
    room = rooms.get(code)

    if (
        not room
        or not room["players"]
        or room["players"][0]["sid"] != request.sid
    ):
        return

    state = clean_state(data.get("state"))

    if state is None:
        return

    if not state["gameOver"]:
        room["turn_index"] = 1 - room["turn_index"]

        state["turn"] = (
            "player1"
            if room["turn_index"] == 0
            else "player2"
        )

    room["last_state"] = state

    room["players"][0]["score"] = state["playerScore"]

    if len(room["players"]) > 1:
        room["players"][1]["score"] = state["computerScore"]

    socketio.emit(
        "online_state",
        {"state": state},
        to=code
    )

    socketio.emit(
        "room_update",
        public_room(room),
        to=code
    )


@socketio.on("online_restart")
def online_restart(data):
    data = data or {}

    code = str(data.get("room_code", "")).upper()
    room = rooms.get(code)

    if (
        not room
        or not room["players"]
        or room["players"][0]["sid"] != request.sid
    ):
        return

    room["turn_index"] = 0
    room["last_state"] = None

    for player in room["players"]:
        player["score"] = 0

    socketio.emit(
        "online_game_restart",
        {},
        to=code
    )

    socketio.emit(
        "room_update",
        public_room(room),
        to=code
    )


@socketio.on("disconnect")
def handle_disconnect():
    room, player_index = find_room_for_sid(request.sid)

    if room is None:
        return

    code = room["room_code"]

    room["players"] = [
        p for p in room["players"]
        if p["sid"] != request.sid
    ]

    room["status"] = "waiting"
    room["turn_index"] = 0
    room["last_state"] = None

    socketio.emit(
        "online_opponent_left",
        {},
        to=code
    )

    if room["players"]:
        socketio.emit(
            "room_update",
            public_room(room),
            to=code
        )

    else:
        rooms.pop(code, None)


# ---------------- START SERVER ----------------

if __name__ == "__main__":
    print("Kancha Game server starting...")
    print("Open Chrome: http://127.0.0.1:5000")

    socketio.run(
        app,
        host="0.0.0.0",
        port=5000,
        debug=True,
        allow_unsafe_werkzeug=True
    )