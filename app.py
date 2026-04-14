from flask import Flask, request, jsonify
import aiohttp
import asyncio
import json
import requests
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
from byte import encrypt_api, Encrypt_ID
from visit_count_pb2 import Info
from freefire_pb2 import Players
from urllib.parse import unquote

app = Flask(__name__)

# Name search credentials
com_garena_msdk_uid = "4698993225"
com_garena_msdk_password = "Account_8HZAWN3VO_BY_SOLANKI_DADY"
com_jwt_generate_url = "https://your_jwt_api_name.vercel.app/api/token"

def load_tokens(server_name):
    try:
        if server_name == "IND":
            path = "token_ind.json"
        elif server_name in {"BR", "US", "SAC", "NA"}:
            path = "token_br.json"
        else:
            path = "token_bd.json"

        with open(path, "r") as f:
            data = json.load(f)

        tokens = [item["token"] for item in data if "token" in item and item["token"] not in ["", "N/A"]]
        return tokens
    except Exception as e:
        app.logger.error(f"❌ Token load error for {server_name}: {e}")
        return []

def get_url(server_name):
    if server_name == "IND":
        return "https://client.ind.freefiremobile.com/GetPlayerPersonalShow"
    elif server_name in {"BR", "US", "SAC", "NA"}:
        return "https://client.us.freefiremobile.com/GetPlayerPersonalShow"
    else:
        return "https://clientbp.ggblueshark.com/GetPlayerPersonalShow"

def parse_protobuf_response(response_data):
    try:
        info = Info()
        info.ParseFromString(response_data)
        
        player_data = {
            "uid": info.AccountInfo.UID if info.AccountInfo.UID else 0,
            "nickname": info.AccountInfo.PlayerNickname if info.AccountInfo.PlayerNickname else "",
            "likes": info.AccountInfo.Likes if info.AccountInfo.Likes else 0,
            "region": info.AccountInfo.PlayerRegion if info.AccountInfo.PlayerRegion else "",
            "level": info.AccountInfo.Levels if info.AccountInfo.Levels else 0
        }
        return player_data
    except Exception as e:
        app.logger.error(f"❌ Protobuf parsing error: {e}")
        return None

async def visit(session, url, token, uid, data):
    headers = {
        "ReleaseVersion": "OB53",
        "X-GA": "v1 1",
        "Authorization": f"Bearer {token}",
        "Host": url.replace("https://", "").split("/")[0]
    }
    try:
        async with session.post(url, headers=headers, data=data, ssl=False) as resp:
            if resp.status == 200:
                response_data = await resp.read()
                return True, response_data
            else:
                return False, None
    except Exception as e:
        app.logger.error(f"❌ Visit error: {e}")
        return False, None

async def send_until_1000_success(tokens, uid, server_name, target_success=1000):
    url = get_url(server_name)
    connector = aiohttp.TCPConnector(limit=0)
    total_success = 0
    total_sent = 0
    first_success_response = None
    player_info = None

    async with aiohttp.ClientSession(connector=connector) as session:
        encrypted = encrypt_api("08" + Encrypt_ID(str(uid)) + "1801")
        data = bytes.fromhex(encrypted)

        while total_success < target_success:
            batch_size = min(target_success - total_success, 1000)
            tasks = [
                asyncio.create_task(visit(session, url, tokens[(total_sent + i) % len(tokens)], uid, data))
                for i in range(batch_size)
            ]
            results = await asyncio.gather(*tasks)
            
            if first_success_response is None:
                for success, response in results:
                    if success and response is not None:
                        first_success_response = response
                        player_info = parse_protobuf_response(response)
                        break
            
            batch_success = sum(1 for r, _ in results if r)
            total_success += batch_success
            total_sent += batch_size
            
            print(f"Progress: {total_success}/{target_success}")

    return total_success, total_sent, player_info

# Name search functions
def get_jwt():
    try:
        params = {'uid': com_garena_msdk_uid, 'password': com_garena_msdk_password}
        response = requests.get(com_jwt_generate_url, params=params, timeout=10)
        if response.status_code == 200:
            return response.json().get("token")
    except Exception as e:
        print("JWT fetch error:", e)
    return None

def encrypt_name(nickname):
    encoded = nickname.encode("utf-8")
    proto_hex = "0a" + format(len(encoded), '02x') + encoded.hex()
    key = bytes([89, 103, 38, 116, 99, 37, 68, 69, 117, 104, 54, 37, 90, 99, 94, 56])
    iv = bytes([54, 111, 121, 90, 68, 114, 50, 50, 69, 51, 121, 99, 104, 106, 77, 37])
    cipher = AES.new(key, AES.MODE_CBC, iv)
    return cipher.encrypt(pad(bytes.fromhex(proto_hex), AES.block_size)).hex()

def search_by_name(nickname):
    jwt_token = get_jwt()
    if not jwt_token:
        return {"error": "❌ Failed to get JWT token."}

    encrypted_data = encrypt_name(nickname)
    url = "https://client.ind.freefiremobile.com/FuzzySearchAccountByName"

    headers = {
        'X-Unity-Version': '2018.4.11f1',
        'ReleaseVersion': 'OB53',
        'Content-Type': 'application/x-www-form-urlencoded',
        'X-GA': 'v1 1',
        'Authorization': f'Bearer {jwt_token}',
        'User-Agent': 'Dalvik/2.1.0 (Linux; U; Android 7.1.2; ASUS_Z01QD Build/QKQ1.190825.002)',
        'Connection': 'Keep-Alive',
        'Accept-Encoding': 'gzip'
    }

    try:
        response = requests.post(url, headers=headers, data=bytes.fromhex(encrypted_data), timeout=10, verify=False)
        if response.status_code == 200 and response.content:
            players = Players()
            players.ParseFromString(response.content)
            return [
                {
                    "accountId": p.accountId,
                    "nickname": p.nickname,
                    "region": p.region,
                    "level": p.level,
                    "lastLogin": p.lastLogin
                } for p in players.player
            ]
        else:
            return {
                "error": "❌ No result or failed request.",
                "status_code": response.status_code,
                "response": response.text
            }
    except Exception as e:
        return {"error": f"❌ Proxy call failed: {str(e)}"}

# ============= ROUTES =============

# Route 1: Visit by UID - Returns JSON
@app.route('/<string:server>/<int:uid>', methods=['GET'])
def send_visits_by_uid(server, uid):
    server = server.upper()
    tokens = load_tokens(server)
    target_success = 1000

    if not tokens:
        return jsonify({"error": "❌ No valid tokens found"}), 500

    total_success, total_sent, player_info = asyncio.run(send_until_1000_success(
        tokens, uid, server, target_success=target_success
    ))

    if player_info:
        return jsonify({
            "fail": target_success - total_success,
            "level": player_info.get("level", 0),
            "likes": player_info.get("likes", 0),
            "nickname": player_info.get("nickname", ""),
            "region": player_info.get("region", ""),
            "success": total_success,
            "uid": player_info.get("uid", 0)
        }), 200
    else:
        return jsonify({"error": "Could not decode player information"}), 500


# Route 2: Visit by Name - Returns SAME JSON (no streaming)
@app.route('/<string:server>/name/<path:nickname>', methods=['GET'])
def send_visits_by_name(server, nickname):
    server = server.upper()
    target_success = 1000
    
    nickname = unquote(nickname).strip()
    
    # Search for player
    search_results = search_by_name(nickname)
    
    if isinstance(search_results, dict) and "error" in search_results:
        return jsonify(search_results), 500
    
    if not search_results:
        return jsonify({"error": f"No players found with nickname: {nickname}"}), 404
    
    # Get first player
    player = search_results[0]
    uid = int(player.get("accountId"))
    
    # Send visits
    tokens = load_tokens(server)
    if not tokens:
        return jsonify({"error": "❌ No valid tokens found"}), 500
    
    total_success, total_sent, player_info = asyncio.run(send_until_1000_success(
        tokens, uid, server, target_success=target_success
    ))
    
    if player_info:
        # SAME JSON STRUCTURE AS UID ROUTE
        return jsonify({
            "fail": target_success - total_success,
            "level": player_info.get("level", 0),
            "likes": player_info.get("likes", 0),
            "nickname": player_info.get("nickname", ""),
            "region": player_info.get("region", ""),
            "success": total_success,
            "uid": player_info.get("uid", 0)
        }), 200
    else:
        return jsonify({"error": "Could not decode player information"}), 500


# Route 3: Search only (optional)
@app.route('/search/<path:nickname>', methods=['GET'])
def search_only(nickname):
    nickname = unquote(nickname).strip()
    result = search_by_name(nickname)
    return jsonify(result)


@app.route("/")
def home():
    return jsonify({
        "message": "𝙁𝙍𝙀𝙀 𝙁𝙄𝙍𝙀 𝙑𝙄𝙎𝙄𝙏'𝙎 𝘼𝙋𝙄 𝘽𝙔 ᴹᴿ〲Ꮪᴏʟᴀɴᴋɪ࿐",
        "endPoint": {
            "by_uid": "/{server}/{uid}",
            "by_name": "/{server}/name/{nickname}",
            "search_only": "/search/{nickname}"
        },
        "examples": {
            "by_uid": "/ind/8350156611",
            "by_name": "/ind/name/ᴹᴿ〲Ꮪᴏʟᴀɴᴋɪ࿐",
            "search_only": "/search/ᴹᴿ〲Ꮪᴏʟᴀɴᴋɪ࿐"
        }
    })

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)