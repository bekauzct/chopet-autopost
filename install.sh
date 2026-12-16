#!/usr/bin/env bash
# Chop.et avto-post botini serverga o'rnatish / sozlash.
#
#   sudo bash install.sh              # o'rnatish yoki sozlamalarni o'zgartirish (qayta ishga tushirsa bo'ladi)
#   sudo bash install.sh --ochirish   # xizmatni o'chirish (ma'lumotlar /opt/chopet-autopost/data da qoladi)
#
# Skript hamma sozlamani o'zi so'raydi va /opt/chopet-autopost/.env ga saqlaydi.
# Boshqa loyihalarga (masalan foog) tegmaydi: alohida foydalanuvchi, alohida papka,
# alohida systemd xizmati, bo'sh port va (xohlasangiz) alohida nginx sayt fayli.
set -Eeuo pipefail

APP=chopet-autopost
APP_DIR=/opt/$APP
APP_USER=chopet
DATA_DIR=$APP_DIR/data
ENV_FILE=$APP_DIR/.env
UNIT=/etc/systemd/system/$APP.service
TTY=/dev/tty
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ -t 1 ]]; then B=$'\e[1m'; G=$'\e[32m'; Y=$'\e[33m'; R=$'\e[31m'; N=$'\e[0m'; else B='' G='' Y='' R='' N=''; fi
say()  { printf '%s\n' "${G}==>${N} $*"; }
info() { printf '    %s\n' "$*"; }
warn() { printf '%s\n' "${Y}DIQQAT:${N} $*"; }
die()  { printf '%s\n' "${R}XATO:${N} $*" >&2; exit 1; }
trap 'die "skript $LINENO-qatorda to'\''xtadi. Yuqoridagi xabarni o'\''qing."' ERR

# ---------- so'rash yordamchilari ----------
ask() {  # ask "Savol" "standart" -> javob
    local q=$1 def=${2-} ans=""
    if [[ -n $def ]]; then printf '%s [%s]: ' "$q" "$def" >"$TTY"; else printf '%s: ' "$q" >"$TTY"; fi
    IFS= read -r ans <"$TTY" || true
    ans=${ans//$'\r'/}
    printf '%s' "${ans:-$def}"
}
mask() { local v=$1; if (( ${#v} > 12 )); then printf '%s…%s' "${v:0:4}" "${v: -4}"; else printf '****'; fi; }
ask_secret() {  # ask_secret "Savol" "hozirgi qiymat" -> javob (ekranda ko'rinmaydi)
    local q=$1 cur=${2-} ans=""
    if [[ -n $cur ]]; then
        printf '%s [saqlangan: %s, o'\''zgartirmaslik uchun Enter]: ' "$q" "$(mask "$cur")" >"$TTY"
    else
        printf '%s (yozganingiz ko'\''rinmaydi): ' "$q" >"$TTY"
    fi
    IFS= read -rs ans <"$TTY" || true
    printf '\n' >"$TTY"
    ans=${ans//$'\r'/}; ans=${ans//[[:space:]]/}
    printf '%s' "${ans:-$cur}"
}
yesno() {  # yesno "Savol" ha|yoq -> 0 = ha
    local q=$1 def=$2 ans
    while true; do
        if [[ $def == ha ]]; then printf '%s (ha/yo'\''q) [ha]: ' "$q" >"$TTY"; else printf '%s (ha/yo'\''q) [yo'\''q]: ' "$q" >"$TTY"; fi
        IFS= read -r ans <"$TTY" || true
        ans=$(printf '%s' "${ans:-$def}" | tr '[:upper:]' '[:lower:]' | tr -d "'\`’ \r")
        case $ans in
            ha|h|yes) return 0 ;;
            yoq|yo|y|n|no) return 1 ;;
            *) printf '  «ha» yoki «yo'\''q» deb yozing.\n' >"$TTY" ;;
        esac
    done
}
get_env() {  # mavjud .env dan qiymat
    [[ -f $ENV_FILE ]] || return 0
    local line
    line=$(grep -E "^$1=" "$ENV_FILE" | tail -n1 || true)
    line=${line#*=}; line=${line%\"}; line=${line#\"}
    printf '%s' "$line"
}
clean() { local v=${1//$'\n'/ }; v=${v//$'\r'/}; printf '%s' "$v"; }

# Maxfiy qiymat buyruq qatorida (ps da) ko'rinmasligi uchun curl sozlamasi stdin orqali beriladi.
HTTP_CODE=""; HTTP_BODY=""
http_get() {  # http_get "url" ["Header: qiymat"]
    local cfg out
    cfg=$(printf 'url = "%s"\n' "$1")
    [[ -n ${2-} ]] && cfg+=$'\n'$(printf 'header = "%s"' "$2")
    out=$(printf '%s\n' "$cfg" | curl -sS -m 25 -K - -w $'\n%{http_code}' 2>/dev/null || true)
    HTTP_CODE=${out##*$'\n'}
    HTTP_BODY=${out%$'\n'*}
    [[ $HTTP_CODE =~ ^[0-9]{3}$ ]] || { HTTP_CODE=000; HTTP_BODY=""; }
}
json() {  # echo json | json kalit kalit ... -> qiymat
    python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    sys.exit(1)
for k in sys.argv[1:]:
    if isinstance(d, list):
        i = int(k); d = d[i] if -len(d) <= i < len(d) else None
    elif isinstance(d, dict):
        d = d.get(k)
    else:
        d = None
    if d is None:
        sys.exit(1)
print(d)' "$@"
}
port_busy() { ss -Hltn "sport = :$1" 2>/dev/null | grep -q .; }

# ---------- root ----------
if [[ $EUID -ne 0 ]]; then
    command -v sudo >/dev/null || die "root huquqi kerak: sudo bash install.sh"
    exec sudo bash "$0" "$@"
fi
[[ -r $TTY ]] || die "skriptni terminalda ishga tushiring (savollar beriladi)."

# ---------- o'chirish ----------
if [[ ${1-} == --ochirish || ${1-} == --uninstall ]]; then
    say "Xizmat to'xtatilmoqda va o'chirilmoqda"
    systemctl disable --now "$APP" 2>/dev/null || true
    rm -f "$UNIT"; systemctl daemon-reload
    for f in /etc/nginx/sites-enabled/$APP.conf /etc/nginx/sites-available/$APP.conf /etc/nginx/conf.d/$APP.conf; do
        if [[ -e $f || -L $f ]]; then rm -f "$f"; info "o'chirildi: $f"; fi
    done
    if command -v nginx >/dev/null && nginx -t >/dev/null 2>&1; then systemctl reload nginx || true; fi
    info "Kod va ma'lumotlar $APP_DIR da qoldi. Butunlay o'chirish: sudo rm -rf $APP_DIR"
    exit 0
fi

cat <<EOF

${B}Chop.et Instagram avto-post boti — o'rnatish${N}
Savollarga javob bering. Qavs ichidagi qiymat standart: Enter bossangiz, o'sha olinadi.
Tokenlar faqat shu serverdagi $ENV_FILE ga yoziladi. Ularni hech kimga yubormang.

EOF

# ---------- 1. tizim paketlari ----------
say "1/7 Kerakli dasturlar tekshirilmoqda"
need_pkgs=()
command -v python3 >/dev/null || need_pkgs+=(python3)
python3 -c 'import venv, ensurepip' 2>/dev/null || need_pkgs+=(python3-venv)
command -v ffprobe >/dev/null || need_pkgs+=(ffmpeg)
command -v curl >/dev/null || need_pkgs+=(curl ca-certificates)
command -v ss >/dev/null || need_pkgs+=(iproute2)
if (( ${#need_pkgs[@]} )); then
    command -v apt-get >/dev/null || die "bu skript Ubuntu/Debian uchun. O'rnating: ${need_pkgs[*]}"
    info "O'rnatiladi: ${need_pkgs[*]}"
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${need_pkgs[@]}" >/dev/null
    # python3-venv paketi ba'zan versiya bilan ataladi (python3.12-venv)
    if ! python3 -c 'import venv, ensurepip' 2>/dev/null; then
        v=$(python3 -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')
        DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "python$v-venv" >/dev/null
    fi
fi
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' \
    || die "Python 3.10 yoki yangisi kerak (serverda: $(python3 -V 2>&1))."
info "Python: $(python3 -V 2>&1 | cut -d' ' -f2), ffmpeg: bor"

# ---------- 2. kod va foydalanuvchi ----------
say "2/7 Kod $APP_DIR ga joylanmoqda"
id -u "$APP_USER" >/dev/null 2>&1 || useradd --system --home-dir "$APP_DIR" --no-create-home --shell /usr/sbin/nologin "$APP_USER"
mkdir -p "$APP_DIR"
if [[ $(realpath "$SRC") != $(realpath "$APP_DIR") ]]; then
    tar -C "$SRC" --exclude=./.git --exclude=./.env --exclude=./data --exclude=./.venv \
        --exclude='__pycache__' --exclude=./.pytest_cache -cf - . | tar -C "$APP_DIR" --no-same-owner -xf -
fi
mkdir -p "$DATA_DIR"
chown -R "$APP_USER:$APP_USER" "$DATA_DIR"
chmod 750 "$DATA_DIR"
if [[ ! -x $APP_DIR/.venv/bin/python ]]; then python3 -m venv "$APP_DIR/.venv"; fi
info "Python kutubxonalari o'rnatilmoqda (1-2 daqiqa)..."
"$APP_DIR/.venv/bin/pip" install -q --disable-pip-version-check --upgrade pip >/dev/null
"$APP_DIR/.venv/bin/pip" install -q --disable-pip-version-check -r "$APP_DIR/requirements.txt"

WAS_ACTIVE=0
systemctl is-active --quiet "$APP" 2>/dev/null && WAS_ACTIVE=1
if [[ -f $ENV_FILE ]]; then info "Oldingi sozlamalar topildi: Enter bossangiz, eskisi qoladi."; fi

# ---------- 3. Telegram ----------
say "3/7 Telegram bot"
cat <<EOF
    Telegram'da @BotFather → /newbot orqali ${B}yangi${N} bot oching (foog botini ishlatmang:
    bitta tokenni ikki dastur birga ishlata olmaydi). U bergan tokenni shu yerga qo'ying.
EOF
BOT_TOKEN=$(get_env BOT_TOKEN)
BOT_NAME=""
while true; do
    BOT_TOKEN=$(ask_secret "Telegram bot tokeni" "$BOT_TOKEN")
    [[ -n $BOT_TOKEN ]] || { warn "token bo'sh bo'lmasin."; continue; }
    http_get "https://api.telegram.org/bot$BOT_TOKEN/getMe"
    if [[ $HTTP_CODE == 200 ]] && BOT_NAME=$(printf '%s' "$HTTP_BODY" | json result username); then
        info "Bot topildi: @$BOT_NAME"
        http_get "https://api.telegram.org/bot$BOT_TOKEN/getWebhookInfo"
        hook=$(printf '%s' "$HTTP_BODY" | json result url 2>/dev/null || true)
        if [[ -n $hook ]]; then
            warn "bu botga webhook ulangan, ya'ni uni boshqa dastur ishlatyapti. Boshqa, yangi bot oching."
            BOT_TOKEN=""; continue
        fi
        break
    fi
    [[ $HTTP_CODE == 000 ]] && die "Telegram'ga ulanib bo'lmadi (internet yoki api.telegram.org yopiq)."
    warn "token noto'g'ri (Telegram javobi: $HTTP_CODE). Qaytadan kiriting."
    BOT_TOKEN=""
done

OWNER_ID=$(get_env OWNER_ID)
if [[ -z $OWNER_ID || $OWNER_ID == 0 ]]; then
    OWNER_ID=""
    if [[ $WAS_ACTIVE == 0 ]]; then
        printf '    Telegram'\''da @%s ni oching, Start (yoki /start) bosing, keyin shu yerda Enter bosing...' "$BOT_NAME" >"$TTY"
        IFS= read -r _ <"$TTY" || true
        http_get "https://api.telegram.org/bot$BOT_TOKEN/getUpdates"
        found=$(printf '%s' "$HTTP_BODY" | python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    sys.exit(0)
for u in reversed(d.get("result") or []):
    m = u.get("message") or u.get("edited_message") or {}
    f = m.get("from") or {}
    if f.get("id") and m.get("chat", {}).get("type") == "private":
        name = (f.get("first_name") or "") + (" @" + f["username"] if f.get("username") else "")
        print(f"{f['"'"'id'"'"']}\t{name}")
        break
' || true)
        if [[ -n $found ]]; then
            cand=${found%%$'\t'*}; who=${found#*$'\t'}
            if yesno "    Bot egasi: $who (ID $cand). Bu sizmisiz?" ha; then OWNER_ID=$cand; fi
        else
            warn "xabar topilmadi."
        fi
    fi
fi
while [[ ! $OWNER_ID =~ ^[0-9]+$ ]]; do
    info "Telegram ID ingizni @userinfobot ga /start yozib bilib olasiz (faqat raqamlar)."
    OWNER_ID=$(ask "Sizning Telegram ID ingiz" "$OWNER_ID")
done
info "Bot faqat shu ID egasiga bo'ysunadi: $OWNER_ID"

# ---------- 4. Rejim va Instagram ----------
say "4/7 Rejim va Instagram"
cur_dry=$(get_env DRY_RUN); cur_dry=${cur_dry:-1}
if [[ $cur_dry == 0 ]]; then def=yoq; else def=ha; fi
cat <<EOF
    SINOV rejimida bot hamma narsani qiladi (so'raydi, tugmalar ishlaydi), lekin Instagram'ga
    hech narsa yubormaydi. Birinchi marta sinov rejimida qoldiring.
EOF
if yesno "Sinov rejimi (DRY_RUN) yoqilsinmi?" "$def"; then DRY_RUN=1; else DRY_RUN=0; fi

IG_API_VERSION=$(get_env IG_API_VERSION); IG_API_VERSION=${IG_API_VERSION:-v25.0}
IG_ACCESS_TOKEN=$(get_env IG_ACCESS_TOKEN)
IG_USER_ID=$(get_env IG_USER_ID)
IG_NAME=""
info "Instagram tokeni qo'llanmaning 2–3-qadamida olinadi (Meta app → Generate token)."
[[ $DRY_RUN == 1 ]] && info "Sinov rejimida shart emas: hozir bo'lmasa, Enter bosing."
while true; do
    IG_ACCESS_TOKEN=$(ask_secret "Instagram access token" "$IG_ACCESS_TOKEN")
    if [[ -z $IG_ACCESS_TOKEN ]]; then
        [[ $DRY_RUN == 1 ]] && break
        warn "ishchi rejimda token majburiy."; continue
    fi
    http_get "https://graph.instagram.com/$IG_API_VERSION/me?fields=user_id,username&access_token=$IG_ACCESS_TOKEN"
    if [[ $HTTP_CODE == 200 ]] && IG_NAME=$(printf '%s' "$HTTP_BODY" | json username); then
        got_id=$(printf '%s' "$HTTP_BODY" | json user_id || true)
        info "Instagram akkaunt: @$IG_NAME"
        [[ -n $got_id ]] && IG_USER_ID=$got_id
        break
    fi
    msg=$(printf '%s' "$HTTP_BODY" | json error message 2>/dev/null || true)
    warn "token ishlamadi ($HTTP_CODE${msg:+: $msg})."
    if [[ $DRY_RUN == 1 ]] && ! yesno "Qaytadan kiritasizmi?" ha; then IG_ACCESS_TOKEN=""; break; fi
    IG_ACCESS_TOKEN=""
done
if [[ -n $IG_ACCESS_TOKEN ]]; then
    IG_USER_ID=$(ask "Instagram user ID (avtomatik topildi)" "$IG_USER_ID")
fi

# ---------- 4b. Facebook orqali postni o'chirish (ixtiyoriy) ----------
FB_API_VERSION=$(get_env FB_API_VERSION); FB_API_VERSION=${FB_API_VERSION:-v25.0}
FB_APP_ID=$(get_env FB_APP_ID)
FB_PAGE_ID=$(get_env FB_PAGE_ID)
FB_PAGE_TOKEN=$(get_env FB_PAGE_TOKEN)
FB_USER_TOKEN=$(get_env FB_USER_TOKEN)
info "Instagram API postni faqat Facebook orqali o'chiradi (qo'llanma 9-qadam). Bu ixtiyoriy."
info "Kerak: Instagram Facebook sahifaga ulangan bo'lsin."
if yesno "Postlarni o'chirish (Facebook orqali) yoqilsinmi?" "$([[ -n $FB_PAGE_TOKEN ]] && echo ha || echo yoq)"; then
    if [[ -n $FB_PAGE_TOKEN ]] && ! yesno "Facebook tokenini yangilaysizmi? (60 kunda bir marta kerak)" yoq; then
        info "Facebook ulanishi o'zgarmadi."
    else
        FB_PAGE_TOKEN=""; FB_USER_TOKEN=""
        while true; do
            FB_APP_ID=$(ask "Meta App ID (App settings → Basic)" "$FB_APP_ID")
            fb_secret=$(ask_secret "Meta App Secret (faqat hozir ishlatiladi, saqlanmaydi)" "")
            fb_short=$(ask_secret "Graph API Explorer'dagi Facebook token" "")
            fb_long=""
            if [[ -n $FB_APP_ID && -n $fb_secret && -n $fb_short ]]; then
                http_get "https://graph.facebook.com/$FB_API_VERSION/oauth/access_token?grant_type=fb_exchange_token&client_id=$FB_APP_ID&client_secret=$fb_secret&fb_exchange_token=$fb_short"
                fb_long=$(printf '%s' "$HTTP_BODY" | json access_token 2>/dev/null || true)
                if [[ -z $fb_long ]]; then
                    msg=$(printf '%s' "$HTTP_BODY" | json error message 2>/dev/null || true)
                    warn "tokenni almashtirib bo'lmadi ($HTTP_CODE${msg:+: $msg})."
                fi
            else
                warn "uchala qiymat ham kerak."
            fi
            fb_secret=""; fb_short=""
            if [[ -n $fb_long ]]; then
                http_get "https://graph.facebook.com/$FB_API_VERSION/me/permissions?access_token=$fb_long"
                if ! printf '%s' "$HTTP_BODY" | python3 -c '
import json, sys
d = json.load(sys.stdin).get("data", [])
sys.exit(0 if any(p.get("permission") == "instagram_manage_contents" and p.get("status") == "granted" for p in d) else 1)' 2>/dev/null; then
                    warn "tokenda instagram_manage_contents ruxsati yo'q (qo'llanma 9-qadam)."
                    fb_long=""
                fi
            fi
            if [[ -n $fb_long ]]; then
                http_get "https://graph.facebook.com/$FB_API_VERSION/me/accounts?fields=id,name,access_token,instagram_business_account&limit=100&access_token=$fb_long"
                # har qator: sahifa_id <TAB> nomi <TAB> ig_id <TAB> sahifa_tokeni (faqat IG ulangan sahifalar)
                pages=$(printf '%s' "$HTTP_BODY" | python3 -c '
import json, sys
for p in json.load(sys.stdin).get("data", []):
    ig = (p.get("instagram_business_account") or {}).get("id")
    if ig and p.get("access_token"):
        print("\t".join([p["id"], p.get("name", "").replace("\t", " "), ig, p["access_token"]]))' 2>/dev/null || true)
                pick=""
                if [[ -n $IG_USER_ID ]]; then
                    pick=$(printf '%s\n' "$pages" | awk -F'\t' -v ig="$IG_USER_ID" '$3 == ig' | head -n1)
                fi
                n=$(printf '%s' "$pages" | grep -c . || true)
                if [[ -z $pick && $n == 1 ]]; then
                    pick=$pages
                    [[ -n $IG_USER_ID ]] && warn "sahifaga ulangan Instagram ID ($(printf '%s' "$pick" | cut -f3)) yuqoridagidan farq qiladi. To'g'ri akkauntmi, tekshiring."
                elif [[ -z $pick && $n -gt 1 ]]; then
                    info "Instagram ulangan sahifalar:"
                    printf '%s\n' "$pages" | awk -F'\t' '{printf "      %d) %s (Instagram ID %s)\n", NR, $2, $3}' >"$TTY"
                    k=$(ask "Qaysi sahifa? (raqam)" "1")
                    [[ $k =~ ^[0-9]+$ ]] && pick=$(printf '%s\n' "$pages" | sed -n "${k}p")
                fi
                if [[ -n $pick ]]; then
                    FB_PAGE_ID=$(printf '%s' "$pick" | cut -f1)
                    FB_PAGE_TOKEN=$(printf '%s' "$pick" | cut -f4)
                    FB_USER_TOKEN=$fb_long
                    info "Facebook sahifa: $(printf '%s' "$pick" | cut -f2). Postni o'chirish yoqildi."
                    info "Facebook tokeni ~60 kun ishlaydi. Keyin install.sh ni qayta ishga tushirib yangilang."
                    break
                fi
                warn "Instagram ulangan Facebook sahifa topilmadi. Instagram'ni sahifaga ulang (qo'llanma 9-qadam)."
            fi
            fb_long=""
            if ! yesno "Qaytadan urinasizmi?" ha; then
                FB_PAGE_TOKEN=""; FB_USER_TOKEN=""; FB_PAGE_ID=""
                info "Postni o'chirish o'chiq qoldi."
                break
            fi
        done
        fb_long=""; pages=""; pick=""
    fi
else
    FB_PAGE_TOKEN=""; FB_USER_TOKEN=""; FB_PAGE_ID=""
fi

# ---------- 5. Port va HTTPS manzil ----------
say "5/7 Port va HTTPS manzil"
WEB_PORT=$(get_env WEB_PORT)
if [[ -z $WEB_PORT ]] || { port_busy "$WEB_PORT" && [[ $WAS_ACTIVE == 0 ]]; }; then
    WEB_PORT=""
    for p in $(seq 8787 8899); do port_busy "$p" || { WEB_PORT=$p; break; }; done
    [[ -n $WEB_PORT ]] || die "8787–8899 oralig'ida bo'sh port topilmadi."
fi
info "Bot faqat ichki 127.0.0.1:$WEB_PORT portida tinglaydi (tashqaridan ochiq emas, foog portlariga tegmaydi)."

PUBLIC_BASE_URL=$(get_env PUBLIC_BASE_URL)
cat <<EOF
    Instagram rasm va videoni https manzildan o'zi yuklab oladi. Buning uchun alohida subdomen kerak,
    masalan ig.sizningdomen.uz. Avval domen DNS'ida shu subdomenni (A yozuv) server IP siga qarating.
EOF
setup_proxy=yoq
[[ $DRY_RUN == 0 && -z $PUBLIC_BASE_URL ]] && setup_proxy=ha
if [[ -n $PUBLIC_BASE_URL ]]; then info "Hozirgi manzil: $PUBLIC_BASE_URL"; fi
if yesno "HTTPS manzilni hozir sozlaymizmi?" "$setup_proxy"; then
    cur_dom=${PUBLIC_BASE_URL#https://}; cur_dom=${cur_dom%%/*}
    while true; do
        DOMAIN=$(ask "Subdomen (faqat nomi, masalan ig.foog.uz)" "$cur_dom")
        DOMAIN=${DOMAIN#http://}; DOMAIN=${DOMAIN#https://}; DOMAIN=${DOMAIN%%/*}
        [[ $DOMAIN =~ ^[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)+$ ]] && break
        warn "noto'g'ri nom."
    done

    if ! command -v nginx >/dev/null; then
        if ! port_busy 80 && ! port_busy 443 && yesno "Serverda nginx yo'q, 80/443 portlar bo'sh. nginx o'rnatilsinmi?" ha; then
            apt-get update -qq; DEBIAN_FRONTEND=noninteractive apt-get install -y -qq nginx >/dev/null
        fi
    fi

    if command -v nginx >/dev/null; then
        if [[ -d /etc/nginx/sites-available && -d /etc/nginx/sites-enabled ]]; then
            SITE=/etc/nginx/sites-available/$APP.conf; LINK=/etc/nginx/sites-enabled/$APP.conf
        else
            SITE=/etc/nginx/conf.d/$APP.conf; LINK=""
        fi
        other=$(nginx -T 2>/dev/null | awk -v d="$DOMAIN" -v me="$APP.conf" '
            /^# configuration file / { f=$4; sub(/:$/,"",f) }
            $1=="server_name" { for (i=2;i<=NF;i++) { s=$i; sub(/;$/,"",s); if (s==d && index(f,me)==0) print f } }' | sort -u || true)
        if [[ -n $other ]]; then
            warn "$DOMAIN boshqa sayt faylida band: $other. Unga tegmayman, boshqa subdomen tanlang yoki o'zingiz sozlang."
        elif [[ -f $SITE ]] && grep -q "server_name $DOMAIN;" "$SITE"; then
            info "nginx sayt fayli allaqachon bor: $SITE"
            backup=$(mktemp); cp -a "$SITE" "$backup"
            sed -i "s#proxy_pass http://127.0.0.1:[0-9]*;#proxy_pass http://127.0.0.1:$WEB_PORT;#g" "$SITE"
            if ! grep -q 'location /mcp/' "$SITE"; then
                # Claude ulanishi uchun /mcp/ yo'lini qo'shamiz (eski o'rnatishdan qolgan fayl)
                awk -v port="$WEB_PORT" '
                    !done && /location \/ \{/ {
                        print "    location /mcp/ {"
                        print "        proxy_pass http://127.0.0.1:" port ";"
                        print "        proxy_set_header Host $host;"
                        print "        proxy_read_timeout 120s;"
                        print "        access_log off;"
                        print "    }"
                        done = 1
                    }
                    { print }' "$SITE" >"$SITE.tmp" && cat "$SITE.tmp" >"$SITE" && rm -f "$SITE.tmp"
                info "nginx: /mcp/ yo'li qo'shildi (Claude ulanishi uchun)."
            fi
            if ! grep -q 'location /panel' "$SITE"; then
                # qo'lda boshqarish paneli uchun /panel yo'li (eski o'rnatishdan qolgan fayl)
                awk -v port="$WEB_PORT" '
                    !done && /location \/ \{/ {
                        print "    location /panel {"
                        print "        proxy_pass http://127.0.0.1:" port ";"
                        print "        proxy_set_header Host $host;"
                        print "        proxy_set_header X-Real-IP $remote_addr;"
                        print "        proxy_read_timeout 300s;"
                        print "        client_max_body_size 90m;"
                        print "    }"
                        done = 1
                    }
                    { print }' "$SITE" >"$SITE.tmp" && cat "$SITE.tmp" >"$SITE" && rm -f "$SITE.tmp"
                info "nginx: /panel yo'li qo'shildi (qo'lda boshqarish paneli)."
            fi
            if nginx -t >/dev/null 2>&1; then
                systemctl reload nginx
            else
                cat "$backup" >"$SITE"
                warn "nginx -t xato berdi, $SITE avvalgi holiga qaytarildi."
            fi
            rm -f "$backup"
        else
            backup=""
            [[ -f $SITE ]] && { backup=$(mktemp); cp -a "$SITE" "$backup"; }
            cat >"$SITE" <<NGX
# $APP: faqat Chop.et avto-post boti uchun. Boshqa saytlarga ta'sir qilmaydi.
# Ochiq yo'llar: /m/ (post fayllari, vaqtincha), /health, /mcp/<maxfiy kalit> (Claude uchun)
# va /panel/ (qo'lda boshqarish paneli, parol bilan).
server {
    listen 80;
    listen [::]:80;
    server_name $DOMAIN;
    client_max_body_size 1m;

    location /m/ {
        proxy_pass http://127.0.0.1:$WEB_PORT;
        proxy_set_header Host \$host;
        proxy_read_timeout 300s;
    }
    location = /health {
        proxy_pass http://127.0.0.1:$WEB_PORT;
    }
    # Claude ulanishi (MCP). Manzilda maxfiy kalit bor, shuning uchun jurnalga yozilmaydi.
    location /mcp/ {
        proxy_pass http://127.0.0.1:$WEB_PORT;
        proxy_set_header Host \$host;
        proxy_read_timeout 120s;
        access_log off;
    }
    # Qo'lda boshqarish paneli (parol so'raydi). Skrinshot yuklash uchun katta hajm.
    location /panel {
        proxy_pass http://127.0.0.1:$WEB_PORT;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_read_timeout 300s;
        client_max_body_size 90m;
    }
    location / {
        return 404;
    }
}
NGX
            [[ -n $LINK ]] && ln -sf "$SITE" "$LINK"
            if nginx -t >/dev/null 2>&1; then
                systemctl reload nginx
                info "nginx sozlandi: $SITE"
            else
                warn "nginx yangi faylni qabul qilmadi, hammasi avvalgi holatga qaytarildi:"
                nginx -t 2>&1 | tail -n 3 | sed 's/^/      /' || true
                if [[ -n $backup ]]; then cp -a "$backup" "$SITE"; else rm -f "$SITE"; [[ -n $LINK ]] && rm -f "$LINK"; fi
                nginx -t >/dev/null 2>&1 && systemctl reload nginx || true
                DOMAIN=""
            fi
            [[ -n $backup ]] && rm -f "$backup"
        fi

        if [[ -n ${DOMAIN-} && -z $other ]]; then
            if ! grep -q "ssl_certificate" "$SITE" 2>/dev/null; then
                if ! command -v certbot >/dev/null; then
                    if yesno "HTTPS sertifikat uchun certbot (bepul, Let's Encrypt) o'rnatilsinmi?" ha; then
                        apt-get update -qq; DEBIAN_FRONTEND=noninteractive apt-get install -y -qq certbot python3-certbot-nginx >/dev/null
                    fi
                fi
                if command -v certbot >/dev/null; then
                    info "certbot email va shartlarga rozilik so'raydi: o'zingiz javob berasiz."
                    certbot --nginx -d "$DOMAIN" --redirect <"$TTY" || warn "sertifikat olinmadi. DNS to'g'ri ekanini tekshirib, skriptni qayta ishga tushiring."
                fi
            fi
            PUBLIC_BASE_URL="https://$DOMAIN"
        fi
    else
        cat <<EOF
    Serverda nginx topilmadi (yoki 80/443 portni boshqa dastur, masalan Docker egallagan).
    O'zingizning proxy'ingizda $DOMAIN uchun faqat /m/ va /health yo'llarini
    http://127.0.0.1:$WEB_PORT ga yo'naltiring va https sertifikat qo'shing.
EOF
        PUBLIC_BASE_URL="https://$DOMAIN"
    fi
fi
if [[ $DRY_RUN == 0 && ! $PUBLIC_BASE_URL =~ ^https:// ]]; then
    warn "ishchi rejim uchun https manzil kerak. Hozircha sinov rejimida qoldiraman."
    DRY_RUN=1
fi

# ---------- 6. Statistika, izohlar, jadval ----------
say "6/7 Post vaqtlari, statistika va izohlar"
SLOTS=$(get_env SLOTS); SLOTS=$(ask "Post vaqtlari (Toshkent vaqti, vergul bilan)" "${SLOTS:-09:00,14:00,19:00}")
SLOTS=${SLOTS// /}
[[ $SLOTS =~ ^([0-2][0-9]:[0-5][0-9],)*[0-2][0-9]:[0-5][0-9]$ ]] || { warn "format noto'g'ri, standart olinadi."; SLOTS=09:00,14:00,19:00; }

GEMINI_MODEL=$(get_env GEMINI_MODEL); GEMINI_MODEL=${GEMINI_MODEL:-gemini-3.5-flash-lite}
GEMINI_API_KEY=$(get_env GEMINI_API_KEY)
info "Izohlarga javob qoralamasini Google Gemini (bepul) yozadi. Kalit: https://aistudio.google.com/apikey"
info "Kalit bo'lmasa Enter bosing: javobni o'zingiz yozasiz."
while true; do
    GEMINI_API_KEY=$(ask_secret "Gemini API kaliti" "$GEMINI_API_KEY")
    [[ -z $GEMINI_API_KEY ]] && break
    http_get "https://generativelanguage.googleapis.com/v1beta/models/$GEMINI_MODEL" "x-goog-api-key: $GEMINI_API_KEY"
    case $HTTP_CODE in
        200) info "Gemini kaliti ishlayapti (model: $GEMINI_MODEL)."; break ;;
        404) warn "kalit to'g'ri, lekin $GEMINI_MODEL modeli topilmadi."
             GEMINI_MODEL=$(ask "Model nomi (ai.google.dev/gemini-api/docs/models)" "gemini-3.6-flash") ;;
        000) warn "Google'ga ulanib bo'lmadi, kalit tekshirilmay saqlanadi."; break ;;
        *)   warn "kalit ishlamadi ($HTTP_CODE)."
             yesno "Qaytadan kiritasizmi?" ha || { GEMINI_API_KEY=""; break; }
             GEMINI_API_KEY="" ;;
    esac
done

BRAND_NOTE=$(get_env BRAND_NOTE)
BRAND_NOTE=$(clean "$(ask "Sahifa haqida 1 gap (qoralama uchun)" "${BRAND_NOTE:-Chop.et (chop.et.uz): bosmaxona, vizitka, banner va boshqa chop etish xizmatlari}")")

say "Claude ulanishi (MCP)"
info "Yoqilsa, Claude'ga connector qo'shib, Instagram'ni chat orqali boshqarasiz."
info "Post, story, javoblar va izohni o'chirish baribir faqat Telegram'dagi tasdig'ingizdan keyin chiqadi."
MCP_SECRET=$(get_env MCP_SECRET)
if yesno "Claude ulanishi yoqilsinmi?" "$([[ -n $MCP_SECRET ]] && echo ha || echo yoq)"; then
    if (( ${#MCP_SECRET} < 24 )); then
        MCP_SECRET=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
    fi
    [[ $PUBLIC_BASE_URL =~ ^https:// ]] || warn "Claude ulanishi uchun https subdomen kerak (5-qadam). Hozircha ishlamaydi."
else
    MCP_SECRET=""
fi

say "Qo'lda boshqarish paneli"
info "Meta app tayyor bo'lguncha Instagram statistikasini, skrinshotlarni va qilgan ishlaringizni"
info "shu panelga kiritasiz: https://<subdomen>/panel/. Meta app ulangach, statistika u yerga o'zi tushadi."
PANEL_PASSWORD_HASH=$(get_env PANEL_PASSWORD_HASH)
if yesno "Panel yoqilsinmi?" ha; then
    if [[ -n $PANEL_PASSWORD_HASH ]] && ! yesno "Panel parolini o'zgartirasizmi?" yoq; then
        info "Panel paroli o'zgarmadi."
    else
        while true; do
            p1=$(ask_secret "Panel uchun yangi parol (kamida 10 belgi, bo'sh joysiz)" "")
            if (( ${#p1} < 10 )); then warn "parol kamida 10 belgi bo'lsin."; continue; fi
            p2=$(ask_secret "Parolni qayta yozing" "")
            if [[ $p1 != "$p2" ]]; then warn "ikki parol bir xil emas."; continue; fi
            # parol buyruq qatoriga chiqmasin: python'ga stdin orqali beriladi, faqat xeshi saqlanadi
            PANEL_PASSWORD_HASH=$(printf '%s' "$p1" | python3 -c '
import hashlib, secrets, sys
pw = sys.stdin.read().encode(); salt = secrets.token_hex(16); it = 200000
print(f"pbkdf2:{it}:{salt}:" + hashlib.pbkdf2_hmac("sha256", pw, bytes.fromhex(salt), it).hex())')
            p1=""; p2=""
            info "Parol saqlandi (faqat xeshi). Brauzer login so'rasa: istalgan nom, masalan chopet, va shu parol."
            break
        done
    fi
    [[ $PUBLIC_BASE_URL =~ ^https:// ]] || warn "Panel https subdomen orqali ochiladi (5-qadam). Subdomen sozlanmaguncha ochilmaydi."
else
    PANEL_PASSWORD_HASH=""
fi

GOOGLE_SHEET_ID=$(get_env GOOGLE_SHEET_ID)
KEYFILE=$DATA_DIR/google-key.json
info "Kunlik statistika har doim $DATA_DIR/insights.csv ga yoziladi. Google Sheets ixtiyoriy (qo'llanma 6-qadam)."
if yesno "Google Sheets jadvaliga ham yozilsinmi?" "$([[ -n $GOOGLE_SHEET_ID ]] && echo ha || echo yoq)"; then
    s=$(ask "Jadval havolasi yoki ID si" "$GOOGLE_SHEET_ID")
    if [[ $s =~ /d/([A-Za-z0-9_-]+) ]]; then s=${BASH_REMATCH[1]}; fi
    GOOGLE_SHEET_ID=$s
    if [[ -f $KEYFILE ]]; then info "Service account kaliti allaqachon bor: $KEYFILE"; fi
    while true; do
        src=$(ask "Service account JSON fayli serverdagi yo'li (bor bo'lsa Enter)" "$([[ -f $KEYFILE ]] && echo "$KEYFILE")")
        [[ -z $src ]] && { warn "kalit fayli yo'q, faqat CSV ga yoziladi."; GOOGLE_SHEET_ID=""; break; }
        [[ -f $src ]] || { warn "fayl topilmadi: $src"; continue; }
        email=$(json client_email <"$src" || true)
        [[ -n $email ]] || { warn "bu service account JSON fayliga o'xshamaydi."; continue; }
        [[ $(realpath "$src") != $(realpath -m "$KEYFILE") ]] && install -m 600 -o "$APP_USER" -g "$APP_USER" "$src" "$KEYFILE"
        chown "$APP_USER:$APP_USER" "$KEYFILE"; chmod 600 "$KEYFILE"
        info "Jadvalni Share qilib, shu email'ni Editor qilib qo'shing: $email"
        break
    done
else
    GOOGLE_SHEET_ID=""
fi

# ---------- 7. .env, xizmat ----------
say "7/7 Sozlamalar saqlanmoqda va xizmat ishga tushirilmoqda"
keep() { local v; v=$(get_env "$1"); printf '%s' "${v:-$2}"; }
tmp=$(mktemp)
{
    echo "# $APP sozlamalari. install.sh yozgan: $(date '+%Y-%m-%d %H:%M'). Hech kimga yubormang."
    echo "BOT_TOKEN=$BOT_TOKEN"
    echo "OWNER_ID=$OWNER_ID"
    echo "IG_USER_ID=$IG_USER_ID"
    echo "IG_ACCESS_TOKEN=$IG_ACCESS_TOKEN"
    echo "IG_API_VERSION=$IG_API_VERSION"
    echo "PUBLIC_BASE_URL=$PUBLIC_BASE_URL"
    echo "WEB_HOST=127.0.0.1"
    echo "WEB_PORT=$WEB_PORT"
    echo "DATA_DIR=$DATA_DIR"
    echo "TIMEZONE=$(keep TIMEZONE Asia/Tashkent)"
    echo "SLOTS=$SLOTS"
    echo "APPROVAL_LEAD_MINUTES=$(keep APPROVAL_LEAD_MINUTES 60)"
    echo "LATE_MINUTES=$(keep LATE_MINUTES 120)"
    echo "DRY_RUN=$DRY_RUN"
    echo "INSIGHTS_ENABLED=$(keep INSIGHTS_ENABLED 1)"
    echo "INSIGHTS_TIME=$(keep INSIGHTS_TIME 23:30)"
    echo "GOOGLE_SHEET_ID=$GOOGLE_SHEET_ID"
    echo "GOOGLE_SERVICE_ACCOUNT_FILE=$([[ -n $GOOGLE_SHEET_ID ]] && echo "$KEYFILE")"
    echo "COMMENTS_ENABLED=$(keep COMMENTS_ENABLED 1)"
    echo "COMMENTS_POLL_MINUTES=$(keep COMMENTS_POLL_MINUTES 10)"
    echo "GEMINI_API_KEY=$GEMINI_API_KEY"
    echo "GEMINI_MODEL=$GEMINI_MODEL"
    echo "BRAND_NOTE=$BRAND_NOTE"
    echo "DMS_ENABLED=$(keep DMS_ENABLED 1)"
    echo "DMS_POLL_MINUTES=$(keep DMS_POLL_MINUTES 5)"
    echo "MCP_SECRET=$MCP_SECRET"
    echo "PANEL_PASSWORD_HASH=$PANEL_PASSWORD_HASH"
    echo "FB_API_VERSION=$FB_API_VERSION"
    echo "FB_APP_ID=$FB_APP_ID"
    echo "FB_PAGE_ID=$FB_PAGE_ID"
    echo "FB_PAGE_TOKEN=$FB_PAGE_TOKEN"
    echo "FB_USER_TOKEN=$FB_USER_TOKEN"
} >"$tmp"
install -m 640 -o root -g "$APP_USER" "$tmp" "$ENV_FILE"
rm -f "$tmp"
info "Saqlandi: $ENV_FILE (faqat root va $APP_USER o'qiy oladi)"

cd "$APP_DIR"
runuser -u "$APP_USER" -- "$APP_DIR/.venv/bin/python" -c \
    "from autopost.config import load_dotenv, Config; load_dotenv('.env'); Config.from_env()" \
    || die "sozlamalarda xato bor (yuqorida yozilgan). Skriptni qayta ishga tushiring."
if [[ $DRY_RUN == 0 ]]; then
    info "Instagram ulanishi tekshirilmoqda..."
    runuser -u "$APP_USER" -- "$APP_DIR/.venv/bin/python" -m autopost check | sed 's/^/      /' \
        || die "Instagram tekshiruvi o'tmadi. Tokenni tekshirib, skriptni qayta ishga tushiring."
fi

cat >"$UNIT" <<UNITEOF
[Unit]
Description=Chop.et Instagram avto-post boti (Telegram orqali tasdiqlash)
After=network-online.target
Wants=network-online.target

[Service]
User=$APP_USER
Group=$APP_USER
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/.venv/bin/python -m autopost run
Restart=always
RestartSec=10
# Boshqa dasturlarga (foog) xalaqit bermasligi uchun cheklovlar
MemoryMax=768M
CPUQuota=60%
Nice=5
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
ReadWritePaths=$DATA_DIR

[Install]
WantedBy=multi-user.target
UNITEOF
systemctl daemon-reload
systemctl enable "$APP" >/dev/null 2>&1
systemctl restart "$APP"
sleep 6
if ! systemctl is-active --quiet "$APP"; then
    journalctl -u "$APP" -n 25 --no-pager || true
    die "xizmat ishga tushmadi (yuqoridagi log)."
fi

if [[ -n $PUBLIC_BASE_URL ]]; then
    http_get "$PUBLIC_BASE_URL/health"
    if [[ $HTTP_CODE == 200 ]]; then info "$PUBLIC_BASE_URL/health ochildi."; else warn "$PUBLIC_BASE_URL/health ochilmadi ($HTTP_CODE). DNS va sertifikatni tekshiring."; fi
fi

mode="SINOV (Instagram'ga hech narsa yuborilmaydi)"
[[ $DRY_RUN == 0 ]] && mode="ISHCHI (tasdiqlangan postlar Instagram'ga chiqadi)"
cat <<EOF

${G}${B}Tayyor!${N} Bot ishlayapti. Rejim: $mode
Telegram'da @$BOT_NAME dan «Bot ishga tushdi» xabari kelishi kerak.
Botga rasm yoki video yuboring, izohni yozing, /hozir bilan sinab ko'ring. Yordam: /yordam

Foydali buyruqlar:
  sudo systemctl status $APP        # holati
  sudo journalctl -u $APP -f        # jonli log (chiqish: Ctrl+C)
  sudo systemctl restart $APP       # qayta ishga tushirish
  sudo bash $SRC/install.sh   # sozlamalarni o'zgartirish yoki ishchi rejimga o'tish
  sudo bash $SRC/install.sh --ochirish   # botni o'chirish
EOF
if [[ -n $MCP_SECRET && $PUBLIC_BASE_URL =~ ^https:// ]]; then
    cat <<EOF

${B}Claude ulanishi:${N} Claude'da Sozlamalar → Connectors → «Add custom connector» ni oching,
nomiga Chop.et Instagram deb yozing va shu manzilni qo'ying:

    $PUBLIC_BASE_URL/mcp/$MCP_SECRET

${Y}Bu manzil kalit vazifasini bajaradi: uni chatga, Telegram'ga yoki boshqa joyga yubormang.${N}
Yangi kalit kerak bo'lsa: .env dagi MCP_SECRET qatorini o'chirib, install.sh ni qayta ishga tushiring.
EOF
fi
if [[ -n $PANEL_PASSWORD_HASH && $PUBLIC_BASE_URL =~ ^https:// ]]; then
    cat <<EOF

${B}Qo'lda boshqarish paneli:${N} $PUBLIC_BASE_URL/panel/
Brauzer login so'raydi: nomiga chopet, parolga o'zingiz qo'ygan parolni yozing. Telegram'da /panel ham shu manzilni beradi.
EOF
fi
