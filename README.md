# Chop.et avto-post bot — o'rnatish qo'llanmasi

Bu bot har kuni **09:00, 14:00 va 19:00** (Toshkent vaqti) da Chop.et Instagram sahifasiga post joylaydi, lekin **faqat siz Telegram'da ✅ bossangiz**. Tasdiqlamasangiz, hech narsa chiqmaydi.

Qo'shimcha:
- **Statistika:** har kuni 23:30 da har post uchun ko'rish, reach, like, izoh, saqlash, ulashish va obunachilar sonini Google Sheets jadvaliga (va `data/insights.csv` ga) yozadi.
- **Story:** `/story` buyrug'idan keyin yuborgan rasm yoki video story bo'lib navbatga tushadi.
- **Izohlar:** Instagram'dagi yangi izohni Telegram'ga javob qoralamasi bilan yuboradi. Javob faqat siz «✅ Javobni yuborish»ni bossangiz chiqadi. Izohni yashirish va o'chirish, post ostidagi izohlarni yopish ham botda.
- **Direct:** yangi xabarni javob qoralamasi bilan yuboradi, javob faqat siz bossangiz ketadi.
- **Claude ulanishi:** botni Claude'ga connector qilib ulasangiz, Instagram'ni chatda boshqarasiz (8-qadam).
- **Postni o'chirish:** Instagram'ni Facebook sahifaga ulasangiz, `/postlar` dagi tugma bilan postni o'chirasiz (9-qadam).
- **Qo'lda panel:** Meta app tayyor bo'lguncha statistika, skrinshot va ish jurnalini `https://<subdomen>/panel/` ga o'zingiz kiritasiz; Meta app ulangach, statistika u yerga o'zi tushadi (10-qadam).

**Eng qisqa yo'l:** 1–3-qadamlarda bot tokeni va Instagram tokenini oling, keyin serverda bitta buyruq bilan o'rnating (4-qadam). Skript hamma sozlamani o'zi so'raydi, kodga kirish shart emas.

> ⚠️ **Hech qachon** token, parol yoki kalit faylini Claude bilan suhbatga, Telegram guruhga yoki GitHub'ga joylamang. Ular faqat serverdagi `.env` faylida turadi. Agar tasodifan biror joyga yuborsangiz, darhol o'sha tokenni bekor qilib yangisini oling.

---

## Qanday ishlaydi

1. Siz botga rasm, video yoki albom (2–10 ta fayl) yuborasiz, izohni fayl ostiga yozasiz. Bot uni **navbatga** qo'yadi.
2. Har post vaqtidan **1 soat oldin** (08:00, 13:00, 18:00) bot navbatdagi postni ko'rsatib so'raydi:
   - **✅ Tasdiqlash** — vaqti kelganda joylanadi
   - **✏️ Izohni o'zgartirish** — yangi matn yozasiz, keyin qayta tasdiqlaysiz
   - **⏭ Keyinroq** — post navbat oxiriga o'tadi, o'rniga keyingisini so'raydi
   - **🗑 O'chirish**
3. Tasdiqlamasangiz: post vaqtidan keyin 2 soatgacha ✅ bossangiz ham darhol joylanadi. 2 soat o'tsa, post joylanmaydi va navbatga qaytadi.
4. Joylangach, bot Instagram'dagi post havolasini yuboradi. Xato bo'lsa, sababini va «🔁 Qayta urinish» tugmasini ko'rsatadi.

Bot buyruqlari: `/navbat`, `/holat`, `/hozir` (navbatdagi postni hozir joylash uchun so'raydi), `/izoh 12`, `/ochir 12`, `/story`, `/postlar` (oxirgi postlar, izohlarni yopish yoki ochish), `/hisob` (obunachilar), `/statistika`, `/bekor`, `/yordam`.

Botga faqat siz (OWNER_ID) buyruq bera olasiz, boshqalarning xabari e'tiborsiz qoladi.

---

## Kerak bo'ladigan narsalar

- Instagram **professional** akkaunt (Creator yoki Business). Sizniki allaqachon Creator.
- **Linux server** (Ubuntu yoki Debian). foog ishlab turgan server bo'laveradi: bot alohida papka, alohida foydalanuvchi va alohida portda ishlaydi, foog'ga tegmaydi.
- Ishchi rejim uchun **subdomen** (masalan `ig.foog.uz`), DNS'da server IP siga qaratilgan. Instagram fayllarni faqat ochiq **https** manzildan yuklab oladi. Sinov rejimi uchun shart emas.

---

## 1-qadam. Telegram bot yaratish

1. Telegram'da **@BotFather** ga `/newbot` yozing, nom va username bering.
2. U bergan **token**ni o'rnatish skripti so'raganda kiritasiz. **Yangi** bot oching: foog botining tokenini ishlatmang, bitta botni ikki dastur birga ishlata olmaydi.
3. Skript sizdan botga /start bosishni so'raydi va Telegram ID ingizni o'zi topadi. Topolmasa, **@userinfobot** dan bilib olasiz.

## 2-qadam. Meta developer app yaratish

1. https://developers.facebook.com ga Facebook hisobingiz bilan kiring (birinchi marta bo'lsa, developer sifatida ro'yxatdan o'tish so'raladi, bu sizning qadamingiz).
2. **My Apps → Create App**. Use case sifatida Instagram'ni boshqarish (**"Manage messaging & content on Instagram"**) ni tanlang.
3. App ichida **Instagram → API setup with Instagram login** bo'limiga o'ting.
4. Ruxsatlar (permissions) ro'yxatida quyidagilar bo'lsin:
   - `instagram_business_basic`
   - `instagram_business_content_publish` — post joylash
   - `instagram_business_manage_comments` — izohlarni o'qish va javob berish
   - `instagram_business_manage_insights` — statistika
   - `instagram_business_manage_messages` — Direct xabarlarni o'qish va javob berish
5. **App roles → Roles** da chop.et.uz akkauntini **Instagram Tester** qilib qo'shing, keyin Instagram ilovasida taklifni qabul qiling (Sozlamalar → Website permissions / Apps and websites → Tester invites). App sizniki va akkaunt sizniki bo'lgani uchun Meta ko'rigi (App Review) shart emas.

## 3-qadam. Token va Instagram ID olish

1. **API setup with Instagram login → Generate access tokens** bo'limida **Add account** bosib chop.et.uz ga kiring.
2. **Generate token** bosing. Chiqqan token 60 kunlik bo'ladi. Uni o'rnatish skripti so'raganda kiritasiz; Instagram user ID ni skript tokendan o'zi topadi.
3. Tokenni hech qayerga (chat, eslatma, GitHub) saqlamang: kerak bo'lsa, shu yerdan qayta olasiz.
4. Bot tokenni har 7 kunda o'zi yangilab turadi. Yangilab bo'lmasa, Telegram'da ogohlantiradi, shunda shu qadamni takrorlaysiz.

## 4-qadam. Serverga o'rnatish (bitta buyruq)

Serverga SSH orqali kiring va quyidagini yozing:

```bash
git clone https://github.com/bekauzct/chopet-autopost.git && cd chopet-autopost && sudo bash install.sh
```

Repo ochiq, shuning uchun GitHub login so'ralmaydi. Kodda hech qanday token yo'q: tokenlar faqat serverdagi `.env` faylida turadi.

Skript o'zi:
- `python3-venv` va `ffmpeg` ni o'rnatadi, kodni `/opt/chopet-autopost` ga joylaydi, `chopet` degan alohida foydalanuvchi ochadi;
- Telegram bot tokeni, Telegram ID, Instagram tokeni, Gemini kaliti, post vaqtlari va boshqa sozlamalarni **so'raydi** va tekshiradi;
- hammasini `/opt/chopet-autopost/.env` ga saqlaydi (faqat root o'qiy oladi);
- **bo'sh port** topadi (8787 dan boshlab), shuning uchun foog portlari bilan to'qnashmaydi;
- xohlasangiz nginx'da **alohida** sayt fayli ochadi (faqat siz bergan subdomen uchun), `nginx -t` bilan tekshiradi, xato bo'lsa hammasini orqaga qaytaradi. foog sayt fayllariga tegmaydi. certbot bilan bepul https sertifikat oladi;
- `chopet-autopost` systemd xizmatini ishga tushiradi (xotira va protsessor cheklangan, foog'ni sekinlashtirmaydi).

Birinchi marta **sinov rejimida** (DRY_RUN) o'rnatiladi. Sozlamani o'zgartirish yoki yangi versiyaga o'tish:

```bash
cd ~/chopet-autopost && git pull && sudo bash install.sh
```
Enter bossangiz, eski qiymat qoladi.

Foydali buyruqlar:
```bash
sudo systemctl status chopet-autopost     # holati
sudo journalctl -u chopet-autopost -f     # jonli log (chiqish: Ctrl+C)
sudo bash install.sh --ochirish           # botni o'chirish (ma'lumotlar qoladi)
```

<details><summary>Qo'lda o'rnatish (dasturchi uchun: Docker yoki systemd)</summary>

`.env.example` ni `.env` qilib nusxalang va to'ldiring (`chmod 600 .env`). Keyin yoki `docker compose -f deploy/docker-compose.yml up -d --build`, yoki venv + `deploy/autopost.service`. HTTPS uchun `deploy/Caddyfile.example` dagi blokni mavjud Caddyfile'ga **qo'shing**, uni almashtirmang: serverdagi boshqa saytlar o'chib qoladi.
</details>

## 5-qadam. Avval sinov rejimida ishga tushiring

Sinov rejimida bot hamma narsani qiladi (so'raydi, tugmalar ishlaydi), lekin **Instagram'ga hech narsa yubormaydi**. Botga bir-ikki rasm yuborib, `/hozir` bilan sinab ko'ring.

Hammasi to'g'ri bo'lsa, ishchi rejimga o'tish uchun skriptni qayta ishga tushiring va «Sinov rejimi yoqilsinmi?» savoliga **yo'q** deb javob bering:
```bash
cd ~/chopet-autopost && sudo bash install.sh
```
Skript Instagram tokeni va https manzilni so'raydi, Instagram'ga ulanishni tekshiradi, keyin botni ishchi rejimda qayta ishga tushiradi. https manzil bo'lmasa, sinov rejimida qoldiradi.

---

## 6-qadam. Statistika uchun Google Sheets (ixtiyoriy)

Bu bo'lmasa ham statistika `/opt/chopet-autopost/data/insights.csv` ga yoziladi. Statistika va izohlar faqat ishchi rejimda ishlaydi.

1. https://console.cloud.google.com da yangi loyiha yarating.
2. **APIs & Services → Library** dan **Google Sheets API** ni yoqing.
3. **IAM & Admin → Service Accounts → Create service account**. Yaratilgach, **Keys → Add key → JSON** bosing va faylni yuklab oling.
4. Faylni serverga yuklang (masalan kompyuteringizdan `scp kalit.json root@server:/root/`). Bu faylni hech kimga yubormang.
5. Google Drive'ingizda yangi jadval (Google Sheets) oching, masalan «Chop.et statistika». **Share** bosib service account email'ini (`...@...iam.gserviceaccount.com`) **Editor** qilib qo'shing.
6. `sudo bash install.sh` ni qayta ishga tushiring: «Google Sheets jadvaliga ham yozilsinmi?» ga **ha** deb, jadval havolasini va kalit fayli yo'lini (`/root/kalit.json`) kiriting. Skript faylni bot papkasiga ko'chiradi va qaysi email'ga Share qilish kerakligini ko'rsatadi. Keyin `/root/kalit.json` ni o'chirib qo'ysangiz bo'ladi.

Bot jadvalda «statistika» varag'ini ochib, har kuni har post uchun bitta qator qo'shadi: sana, post turi, havola, izohning boshi, reach, views, likes, comments, saved, shares, o'rtacha ko'rish vaqti (Reels), obunachilar. `/statistika` buyrug'i bilan hozir ham yozdirish mumkin.

Jadval sizning Google Drive'ingizda bo'lgani uchun, men (Claude) uni ulangan Google Sheets orqali o'qib, qaysi mavzu ko'proq ko'rilayotganini aytib bera olaman.

## 7-qadam. Izohlarga javob

- Bot har 10 daqiqada yangi izohlarni tekshiradi. Birinchi ishga tushganda eski izohlarni faqat eslab qoladi, sizni bezovta qilmaydi.
- Har yangi izoh Telegram'ga keladi: **✅ Javobni yuborish**, **✏️ O'zgartirish**, **⏭ O'tkazib yuborish**.
- O'zgartirsangiz, yangi matn darhol chiqmaydi: yana «Javobni yuborish»ni bosasiz.
- Javob qoralamasini **Google Gemini** yozadi (bepul). Kalitni https://aistudio.google.com/apikey dan Google hisobingiz bilan oling va o'rnatish skripti so'raganda kiriting (yoki `.env` dagi `GEMINI_API_KEY=` ga). Kalit bo'lmasa, javobni o'zingiz yozasiz. Bepul limit tugasa, o'sha izoh qoralamasiz keladi, bot ishlashda davom etadi. Model `GEMINI_MODEL` da (standart `gemini-3.5-flash-lite`); Google uni o'zgartirsa, shu qatorni almashtirasiz. `BRAND_NOTE` ga sahifa haqida 1-2 gap yozsangiz, qoralamalar aniqroq bo'ladi. Qoralama narx, muddat yoki manzilni o'ylab topmaydi, bunday savolga Direct'ga yozishni taklif qiladi.
- Eslatma: Google bepul darajada yuborilgan matnlardan o'z mahsulotlarini yaxshilash uchun foydalanishi mumkin. Izohlar baribir ochiq matn, lekin maxfiy narsa yubormang.

## Izohlarni boshqarish

- Har izoh xabarida **🙈 Yashirish** (izohni faqat yozgan odam ko'radi, qaytarib ko'rsatsa bo'ladi) va **🗑 O'chirish** bor. O'chirish qaytarilmaydi, shuning uchun bot yana bir marta «Ha, o'chirish» deb so'raydi.
- `/postlar` oxirgi 8 ta postni ko'rsatadi, har birida **💬 Izohlarni yopish / ochish** tugmasi bor.

## Direct xabarlar

- Bot har 5 daqiqada Direct'ni tekshiradi (webhook kerak emas). Birinchi ishga tushganda eski xabarlarni faqat eslab qoladi.
- Yangi xabar Telegram'ga Gemini qoralamasi bilan keladi: **✅ Javobni yuborish**, **✏️**, **⏭**. Javob faqat siz bossangiz ketadi.
- Instagram qoidasi: odam yozganidan keyin **24 soat** ichida javob berish mumkin. Kech bo'lsa, bot aytadi va javobni ilovadan yozasiz.
- Kerakli ruxsat: `instagram_business_manage_messages` (2-qadam). App va akkaunt sizniki bo'lgani uchun App Review shart emas. Ruxsatni keyinroq qo'shsangiz, 3-qadamdagi tokenni **qaytadan** oling va `install.sh` ni qayta ishga tushirib kiriting. Ruxsat bo'lmasa, bot bir marta ogohlantiradi va Direct kuzatuvini to'xtatadi, qolgani ishlayveradi.
- Instagram ilovasida **Sozlamalar → Xabarlar → Ulangan vositalar (Connected tools)** da xabarlarga ruxsat yoqilgan bo'lishi kerak.

## 8-qadam. Claude'ga ulash (ixtiyoriy)

Bot ichida Claude uchun MCP server bor. Ulasangiz, Claude chatida «oxirgi postlar statistikasi qanday?», «shu izohga javob tayyorla», «ertangi post uchun shu rasmni navbatga qo'y» deb yozasiz.

1. `install.sh` «Claude ulanishi yoqilsinmi?» deb so'raganda **ha** deng. https subdomen (5-qadam) kerak.
2. Skript oxirida `https://<subdomen>/mcp/<maxfiy kalit>` manzilini ko'rsatadi.
3. Claude'da **Sozlamalar → Connectors → Add custom connector**: nomi `Chop.et Instagram`, manzil o'sha. foog connectorini qanday qo'shgan bo'lsangiz, xuddi shunday.

Xavfsizlik:
- Bu manzil parol kabi: chatga, Telegram'ga yoki GitHub'ga yozmang. Yangi kalit uchun `.env` dagi `MCP_SECRET` ni o'chirib, `install.sh` ni qayta ishga tushiring.
- Claude **post, story, izohga javob, Direct javobi, izohni va postni o'chirish**ni o'zi bajara olmaydi: bular Telegram'ga tasdiqlash uchun keladi.
- Claude darhol qila oladigani faqat qaytariladigan amallar: izohni yashirish yoki ko'rsatish, post izohlarini yopish yoki ochish, navbatdagi post matnini o'zgartirish yoki navbatdan olib tashlash. Har biri haqida Telegram'ga xabar keladi.
- Claude post uchun faylni faqat ochiq **https** manzildan oladi (server ichki tarmog'iga so'rov yubormaydi), 100 MB gacha.

## 9-qadam. Postlarni o'chirish (Facebook orqali, ixtiyoriy)

Instagram API postni faqat **Facebook Login** orqali o'chiradi. Boshqa hamma narsa (post, izoh, Direct) avvalgidek Instagram tokeni bilan ishlaydi, bu qadam faqat o'chirish uchun.

1. **Instagram'ni Facebook sahifaga ulang.** Instagram ilovasi → Profilni tahrirlash → **Sahifa** → Chop.et Facebook sahifasini tanlang (yo'q bo'lsa, shu yerda yarating). Yoki Facebook sahifa → Sozlamalar → **Bog'langan akkauntlar** → Instagram → Ulash.
2. **Meta app'ga Facebook Login qo'shing.** developers.facebook.com → app'ingiz → **Use cases** → «Manage messaging & content on Instagram» → Customize → **API setup with Facebook login**. Ruxsatlar: `instagram_basic`, `instagram_manage_contents`, `pages_show_list`, `pages_read_engagement`.
3. **App ID va App Secret.** App settings → Basic. App Secret faqat `install.sh` da bir marta kiritiladi va saqlanmaydi.
4. **Facebook token.** developers.facebook.com/tools/explorer (Graph API Explorer) → Meta App: o'zingizniki → **User Token** → yuqoridagi 4 ta ruxsatni qo'shing → **Generate Access Token** → Facebook'da sahifani tanlab ruxsat bering → tokenni nusxalang. Tokenni faqat serverdagi `install.sh` ga kiriting, chatga yozmang.
5. `sudo bash install.sh` → «Postlarni o'chirish (Facebook orqali) yoqilsinmi?» → **ha**, keyin App ID, App Secret va tokenni kiriting. Skript tokenni 60 kunlikka almashtiradi, Instagram ulangan sahifani o'zi topadi va `.env` ga saqlaydi.

Ishlatish:
- Telegram'da `/postlar` → post ostidagi **🗑 Postni o'chirish** → **Ha, Instagram'dan o'chirish**. O'chgan post qaytarilmaydi.
- Claude'dan «shu postni o'chir» desangiz, Telegram'ga tasdiq so'rovi keladi; o'zi o'chirmaydi.

Bilish kerak:
- Karuselning bitta rasmini o'chirib bo'lmaydi, faqat butun albom o'chadi. Reklama qilingan postlar o'chmaydi.
- Facebook tokeni taxminan **60 kun** ishlaydi. Keyin o'chirish xato beradi: `install.sh` ni qayta ishga tushirib, «Facebook tokenini yangilaysizmi?» ga **ha** deng.
- Sahifa topilmasa: Instagram rostdan sahifaga ulanganini tekshiring. Sahifa Business portfoliodagi bo'lsa, Explorer'da `business_management` ruxsatini ham qo'shing.
- Direct xabarlar Instagram tokeni bilan qoladi: Facebook orqali Direct uchun Meta tasdiqlagan (verified) biznes kerak.

## 10-qadam. Qo'lda boshqarish paneli (Meta app tayyor bo'lguncha)

Instagram tokeni hali yo'q bo'lsa ham bot ishlaydi: Instagram statistikasini va qilgan ishlaringizni panelga qo'lda yozasiz, skrinshot yuklaysiz. Claude ulanishi yoqilgan bo'lsa, Claude panelni o'qiydi va skrinshotlarni ko'radi.

1. https subdomen kerak (4-qadamdagi skript «HTTPS manzilni hozir sozlaymizmi?» deb so'raydi). Domen DNS'ida subdomenni server IP siga qarating.
2. `sudo bash install.sh` → «Panel yoqilsinmi?» → **ha**, keyin panel parolini ikki marta yozing (kamida 10 belgi). Serverda faqat parolning xeshi saqlanadi.
3. Brauzerda `https://<subdomen>/panel/` ni oching. Login so'ralganda nomiga `chopet`, parolga o'zingiznikini yozing. Telegram'da `/panel` buyrug'i ham manzilni beradi.

Panelda:
- **+ Statistika:** kunlik akkaunt raqamlari (obunachilar, reach, ko'rishlar, profil tashrifi va h.k.) va skrinshotlar. «1,2K» yoki «3 450» ko'rinishida yozsa bo'ladi.
- **+ Post / Story:** har post yoki story statistikasi, havolasi va skrinshoti.
- **+ Ish:** Instagram'da qilgan ishlaringiz jurnali (post joylandi, izohlarga javob berildi va h.k.).
- **Yo'riqnoma:** qaysi raqam Instagram'ning qayerida turishi, Claude'dan nimani so'rash mumkinligi.
- Bosh sahifada obunachilar grafigi, 7 va 30 kunlik o'zgarish, eng ko'p ko'rilgan postlar; hammasini CSV qilib yuklab olish mumkin.

Claude bilan: «Chop.et panelidagi bugungi skrinshotlarni o'qib, raqamlarni yozib qo'y» yoki «oxirgi 30 kunda qaysi postlar yaxshi ishladi?» deb yozasiz. Claude panelga yozsa, Telegram'ga xabar keladi; Instagram'ga hech narsa joylamaydi.

**Avtomatik rejimga o'tish:** Meta app va Instagram tokenini olgach (2–3-qadam), `git pull && sudo bash install.sh` qiling, tokenni kiriting va sinov rejimini o'chiring. Shundan keyin har kuni 23:30 da obunachilar va har post statistikasi panelga o'zi yoziladi («Meta API» belgisi bilan). Qo'lda yozuvlar o'chmaydi.

## Instagram API nima qila olmaydi

Meta API'sining o'zi quyidagilarga ruxsat bermaydi, shuning uchun bot ham qila olmaydi:
- Joylangan postning matnini tahrirlash (faqat izohlarni yopish/ochish mumkin).
- Postni o'chirish faqat Facebook orqali (9-qadam); karuselning bitta rasmini o'chirib bo'lmaydi.
- Profil (bio, rasm, nom), obuna bo'lish, layk bosish, reklama, odam belgilash (tag).

---

## Postlarni boshqa yo'l bilan qo'shish

**Papka orqali** (katta videolar yoki men tayyorlagan kontent uchun): `/opt/chopet-autopost/data/inbox/` ichida har post uchun alohida papka oching:
```
/opt/chopet-autopost/data/inbox/2026-12-15-vizitka/
    01.jpg
    02.jpg
    caption.txt     # izoh va heshteglar
```
Bot papkani 1 daqiqadan keyin navbatga oladi va `data/inbox/_olindi/` ga ko'chiradi. Shu yo'l bilan men (Claude) har kuni kontentni tayyorlab, shu papkaga qo'yib bera olaman; buni alohida yoqish kerak bo'ladi.

**Buyruq qatori orqali:**
```bash
cd /opt/chopet-autopost
sudo -u chopet .venv/bin/python -m autopost add --caption-file izoh.txt slayd-1.png slayd-2.png
sudo -u chopet .venv/bin/python -m autopost list
```
Fayllar `chopet` foydalanuvchisi o'qiy oladigan joyda bo'lsin (masalan `/opt/chopet-autopost/data/`).

---

## Cheklovlar

- Telegram bot **20 MB** dan katta faylni yuklab ololmaydi. Kattaroq videoni `data/inbox/` papkasi orqali qo'shing.
- Gemini bepul limiti tugasa, izoh qoralamasiz keladi (javobni o'zingiz yozasiz), bot to'xtamaydi.
- Karuselda ko'pi bilan **10** ta fayl. Hamma rasmlar birinchi rasm nisbatiga kesiladi (Chop.et slaydlari 4:5, mos keladi).
- Instagram faqat JPEG rasm qabul qiladi: bot PNG ni o'zi JPEG ga o'giradi.
- Reels: 9:16 (1080x1920), H.264 + AAC, 3 soniyadan 15 daqiqagacha.
- Izoh 2200 belgi, ko'pi bilan 30 ta heshteg.
- API orqali sutkasiga 100 tagacha post (kuniga 3 ta bemalol sig'adi).
- Story: bitta rasm (JPEG) yoki 3–60 soniyali video; stiker va matn qo'shib bo'lmaydi, izoh matni ko'rinmaydi.
- Direct: faqat oxirgi 24 soatda yozganlarga javob, matn 1000 baytgacha; har suhbatda oxirgi 20 ta xabar o'qiladi.
- Bot joylash paytida o'chib qolsa, o'sha postni qayta joylamaydi (ikki marta chiqib qolmasligi uchun): Instagram'ni tekshirib, «Qayta urinish»ni o'zingiz bosasiz.

## Sozlamalar (`.env`)

Asosiy sozlamalarni `install.sh` so'raydi. Quyidagilarni kerak bo'lsa `/opt/chopet-autopost/.env` da o'zgartirib, `sudo systemctl restart chopet-autopost` qilasiz.

| O'zgaruvchi | Ma'nosi |
|---|---|
| `SLOTS` | Post vaqtlari, standart `09:00,14:00,19:00` |
| `APPROVAL_LEAD_MINUTES` | So'rov necha daqiqa oldin kelsin (60). Kechqurun hammasini tasdiqlab qo'ymoqchi bo'lsangiz, kattaroq qiling |
| `LATE_MINUTES` | Vaqti o'tgandan keyin ham necha daqiqagacha tasdiqlash mumkin (120) |
| `DRY_RUN` | `1` — sinov, Instagram'ga hech narsa ketmaydi |
| `INSIGHTS_TIME` | Statistika yoziladigan vaqt (23:30) |
| `COMMENTS_POLL_MINUTES` | Izohlar necha daqiqada tekshirilsin (10) |
| `GEMINI_MODEL` | Qoralama yozadigan Gemini modeli (`gemini-3.5-flash-lite`) |
| `DMS_ENABLED` | `0` — Direct kuzatilmaydi (standart `1`) |
| `DMS_POLL_MINUTES` | Direct necha daqiqada tekshirilsin (5) |
| `MCP_SECRET` | Claude ulanishi kaliti; bo'sh bo'lsa ulanish o'chiq |
| `PANEL_PASSWORD_HASH` | Panel parolining xeshi (`install.sh` yozadi); bo'sh bo'lsa panel o'chiq |
| `FB_PAGE_TOKEN`, `FB_USER_TOKEN` | Postni o'chirish uchun Facebook tokenlari (`install.sh` yozadi); bo'sh bo'lsa o'chirish o'chiq |

## Dasturchi uchun

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```
Sinovlar Instagram va Telegram'ni soxta (mock) javoblar bilan tekshiradi. Kod tuzilishi: `service.py` (jadval va tasdiqlash), `instagram.py` (Instagram API), `bot.py` (Telegram), `web.py` (fayllarni Instagram'ga berish), `comments.py`, `dms.py` (Direct), `mcp.py` (Claude ulanishi), `panel.py` va `panel_web.py` (qo'lda panel), `insights.py`, `inbox.py`, `media.py`, `db.py` (SQLite).
