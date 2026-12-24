"""What the Telegram bot says, in English, Latvian and Russian. The words are the driver page's (frontend/src/driver/i18n.ts):
change both together.

TODO native speaker: LV and RU here were not checked by a native speaker yet.
"""
LANGS = {"lv": "Latviešu", "ru": "Русский", "en": "English"}

EN = {
    "help_driver": ("FleetMind driver bot\nTap the buttons, or send:\n/job: today's job\n/arrived: arrived at the stop\n"
                    "/loaded: loading done\n/delivered [name of the receiver]: delivery done\n/problem [what is wrong]: report a problem\n"
                    "/break: start your break\n/language: LV, RU or EN\n/help: this list\n"
                    "Photos: send them here. Live location: paperclip, Location, Share my live location."),
    "help_admin": ("FleetMind admin bot\n/summary: today so far\nYou also get a daily summary.\n/language: LV, RU or EN\n"
                   "/help: this list"),
    "help_new": "Hello! Get a code on the FleetMind driver page or from your company admin, then send: /start 12345678",
    "bad_code": "That code isn't valid (codes work once, for 15 minutes). Get a new one on the driver page or from your company admin.",
    "too_many": "Too many wrong codes. Try again in {n} min.",
    "off": "Telegram is turned off for your company. Ask your company admin, or use the FleetMind app.",
    "connected": "Connected as {name}.",
    "other_role": "This bot is for drivers and the company admin.",
    "no_vehicle": "No vehicle is linked to your account. Ask your company admin.",
    "language": "Choose the language", "language_set": "English it is.",
    "retry": "FleetMind is being updated. Nothing was sent, try again in a moment.",
    # buttons
    "b_job": "Today", "b_arrived": "I've arrived", "b_loaded": "Loaded, leave now", "b_delivered": "Hand over the load",
    "b_break": "Start break", "b_problem": "Report a problem", "b_language": "Language", "b_send": "Send",
    "b_cancel": "Cancel", "b_no_name": "Delivered, no name", "b_summary": "Today so far",
    # answers
    "done": "Sent. Dispatch has been told.", "not_now": "Not now: that doesn't fit your job right now.",
    "old_button": "This button is old or already used. Nothing was sent. Tap a newer one, or send /job.",
    "late": "That message arrived late, so nothing was sent. Look at your job and send it again.",
    "cancelled": "Cancelled.",
    "who_received": "Who received it? Send the name of the receiver.",
    "whats_wrong": "What's wrong? Send it in one message, or tap Send without a text.",
    "reported": "Problem reported, help is on the way.",
    "photo_saved": "Photo sent, order {job}.", "photo_again": "This photo is already on order {job}.",
    "photo_no_job": "No order to add photos to.", "photo_max": "At most {n} photos per order.",
    "photo_big": "The photo is too big (at most {n} MB).", "photo_kind": "Only photos (JPEG, PNG or WebP) can be sent.",
    "photo_failed": "Photo not sent. Send it again.",
    "loc_on": "Live location is on. Dispatch sees where {v} is until you stop sharing.",
    "loc_simulation": "This company is a simulation, so your location isn't used. You can stop sharing it.",
    "loc_tracker": "{v} already has a GPS tracker, so your location isn't used. You can stop sharing it.",
    "loc_other": "Another phone already shares the location of {v}, so yours isn't used.",
    "loc_static": "Share your live location instead: paperclip, Location, Share my live location.",
    # today's job
    "no_job": "{v}: no job right now. Dispatch will send you one.", "order": "order", "urgent": "Urgent",
    "hazmat": "Dangerous goods (ADR)", "deadline": "arrive by", "next": "Next", "eta": "ETA", "late_min": "min late",
    "drive_left": "Driving left today", "you_can": "You can send", "on_break": "On a break", "h": "h",
    "stops": {"to_pickup": "Pick up at", "loading": "Pick up at", "to_dropoff": "Deliver to", "unloading": "Deliver to",
              "to_fuel": "Fuel or charge stop", "to_depot": "Back to depot"},
    "hw": {
        "break_soon": "Break due in {t} of driving", "break_now": "Stop for your break now",
        "break_over": "Over 4 h 30 without a break. Stop now.",
        "day_extend": "9 h reached. You may drive up to 10 h today, otherwise rest now.",
        "day_soon": "Only {t} of driving left today", "day_now": "No driving left today. Daily rest now.",
        "day_over": "Over today’s driving limit. Stop now.",
        "week_soon": "Only {t} of driving left this week", "week_now": "No driving left this week",
        "week_over": "Over the 56 h weekly limit. Stop now.",
        "fortnight_soon": "Only {t} left in the 2-week limit (90 h)", "fortnight_now": "2-week limit (90 h) reached",
        "fortnight_over": "Over the 2-week limit (90 h). Stop now.",
        "rest_soon": "Start your daily rest within {t}", "rest_over": "Your daily rest is overdue",
        "weekly_rest_soon": "Weekly rest due within {t}", "weekly_rest_over": "Your weekly rest is overdue"},
    # the admin's summary
    "s_title": "FleetMind daily summary", "s_delivered": "Delivered: {n} ({pct}% on time, {late} late)",
    "s_open": "Open orders: {n} ({waiting} waiting for a vehicle)", "s_decisions": "Decisions for you: {n} waiting",
    "s_auto": "AI decisions made by itself: {n}", "s_km": "Driven: {n} km", "s_broken": "Broken down now", "s_none": "none",
    "s_alerts": "Latest alerts", "s_sample": "(Sample data: simulated fleet)",
}

# TODO native speaker: check
LV = {
    "help_driver": ("FleetMind vadītāja bots\nSpied pogas vai sūti:\n/job: šodienas darbs\n/arrived: esmu ieradies\n"
                    "/loaded: iekrauts\n/delivered [saņēmēja vārds]: piegādāts\n/problem [kas noticis]: ziņot par problēmu\n"
                    "/break: sākt pārtraukumu\n/language: LV, RU vai EN\n/help: šis saraksts\n"
                    "Foto: sūti tos šeit. Atrašanās vieta tiešraidē: saspraude, Atrašanās vieta, Kopīgot tiešraidē."),
    "help_admin": ("FleetMind administratora bots\n/summary: šodien līdz šim\nTu saņem arī dienas kopsavilkumu.\n"
                   "/language: LV, RU vai EN\n/help: šis saraksts"),
    "help_new": "Sveiki! Saņem kodu FleetMind vadītāja lapā vai no uzņēmuma administratora un nosūti: /start 12345678",
    "bad_code": "Kods nav derīgs (kods der vienu reizi, 15 minūtes). Saņem jaunu vadītāja lapā vai no uzņēmuma administratora.",
    "too_many": "Pārāk daudz nepareizu kodu. Mēģini vēlreiz pēc {n} min.",
    "off": "Tavā uzņēmumā Telegram ir izslēgts. Jautā uzņēmuma administratoram vai lieto FleetMind lapu.",
    "connected": "Savienots kā {name}.",
    "other_role": "Šis bots ir vadītājiem un uzņēmuma administratoram.",
    "no_vehicle": "Tavam kontam nav piesaistīts auto. Jautā uzņēmuma administratoram.",
    "language": "Izvēlies valodu", "language_set": "Turpmāk latviski.",
    "retry": "FleetMind tiek atjaunināts. Nekas nav nosūtīts, pēc brīža mēģini vēlreiz.",
    "b_job": "Šodien", "b_arrived": "Esmu ieradies", "b_loaded": "Iekrauts, braucu", "b_delivered": "Nodot kravu",
    "b_break": "Sākt pārtraukumu", "b_problem": "Ziņot par problēmu", "b_language": "Valoda", "b_send": "Sūtīt",
    "b_cancel": "Atcelt", "b_no_name": "Piegādāts, bez vārda", "b_summary": "Šodien līdz šim",
    "done": "Nosūtīts. Dispečers zina.", "not_now": "Tagad ne: tas šobrīd neatbilst tavam darbam.",
    "old_button": "Šī poga ir veca vai jau izmantota. Nekas nav nosūtīts. Spied jaunāku vai sūti /job.",
    "late": "Ziņa pienāca par vēlu, tāpēc nekas nav nosūtīts. Apskati darbu un sūti vēlreiz.",
    "cancelled": "Atcelts.",
    "who_received": "Kas saņēma? Nosūti saņēmēja vārdu.",
    "whats_wrong": "Kas noticis? Nosūti vienā ziņā vai spied Sūtīt bez teksta.",
    "reported": "Problēma paziņota, palīdzība ceļā.",
    "photo_saved": "Foto nosūtīts, pasūtījums {job}.", "photo_again": "Šis foto jau ir pie pasūtījuma {job}.",
    "photo_no_job": "Nav pasūtījuma, kam pievienot foto.", "photo_max": "Ne vairāk kā {n} foto vienam pasūtījumam.",
    "photo_big": "Foto ir par lielu (ne vairāk kā {n} MB).", "photo_kind": "Var sūtīt tikai foto (JPEG, PNG vai WebP).",
    "photo_failed": "Foto nav nosūtīts. Sūti vēlreiz.",
    "loc_on": "Atrašanās vieta tiešraidē ir ieslēgta. Dispečers redz, kur ir {v}, līdz pārtrauksi kopīgošanu.",
    "loc_simulation": "Šis uzņēmums ir simulācija, tāpēc tava atrašanās vieta netiek izmantota. Vari pārtraukt kopīgošanu.",
    "loc_tracker": "{v} jau ir GPS iekārta, tāpēc tava atrašanās vieta netiek izmantota. Vari pārtraukt kopīgošanu.",
    "loc_other": "{v} atrašanās vietu jau kopīgo cits telefons, tāpēc tavējā netiek izmantota.",
    "loc_static": "Kopīgo atrašanās vietu tiešraidē: saspraude, Atrašanās vieta, Kopīgot tiešraidē.",
    "no_job": "{v}: šobrīd nav darba. Dispečers drīz atsūtīs jaunu.", "order": "pasūtījums", "urgent": "Steidzami",
    "hazmat": "Bīstamā krava (ADR)", "deadline": "ierasties līdz", "next": "Tālāk", "eta": "Ierašanās", "late_min": "min kavējas",
    "drive_left": "Šodien atlicis braukt", "you_can": "Vari sūtīt", "on_break": "Pārtraukumā", "h": "h",
    "stops": {"to_pickup": "Iekraut", "loading": "Iekraut", "to_dropoff": "Piegādāt uz", "unloading": "Piegādāt uz",
              "to_fuel": "Uzpilde vai uzlāde", "to_depot": "Atpakaļ uz bāzi"},
    "hw": {
        "break_soon": "Pārtraukums pēc {t} braukšanas", "break_now": "Apstājies pārtraukumam tagad",
        "break_over": "Vairāk nekā 4 h 30 bez pārtraukuma. Apstājies.",
        "day_extend": "Sasniegtas 9 h. Šodien drīkst braukt līdz 10 h, citādi atpūta tagad.",
        "day_soon": "Šodien atlicis tikai {t} braukšanas", "day_now": "Šodien braukšanas laiks beidzies. Diennakts atpūta.",
        "day_over": "Pārsniegts dienas braukšanas laiks. Apstājies.",
        "week_soon": "Šonedēļ atlicis tikai {t} braukšanas", "week_now": "Šonedēļ braukšanas laiks beidzies",
        "week_over": "Pārsniegts 56 h nedēļas limits. Apstājies.",
        "fortnight_soon": "Divu nedēļu limitā (90 h) atlicis tikai {t}", "fortnight_now": "Sasniegts divu nedēļu limits (90 h)",
        "fortnight_over": "Pārsniegts divu nedēļu limits (90 h). Apstājies.",
        "rest_soon": "Sāc diennakts atpūtu {t} laikā", "rest_over": "Diennakts atpūta nokavēta",
        "weekly_rest_soon": "Nedēļas atpūta jāsāk {t} laikā", "weekly_rest_over": "Nedēļas atpūta nokavēta"},
    "s_title": "FleetMind dienas kopsavilkums", "s_delivered": "Piegādāti: {n} ({pct}% laikā, {late} kavēti)",
    "s_open": "Atvērti pasūtījumi: {n} ({waiting} gaida auto)", "s_decisions": "Lēmumi, kas gaida tevi: {n}",
    "s_auto": "MI lēmumi bez cilvēka: {n}", "s_km": "Nobraukts: {n} km", "s_broken": "Tagad salūzuši", "s_none": "neviens",
    "s_alerts": "Pēdējie brīdinājumi", "s_sample": "(Parauga dati: simulēts autoparks)",
}

# TODO native speaker: check
RU = {
    "help_driver": ("Бот FleetMind для водителя\nНажимайте кнопки или отправьте:\n/job: заказ на сегодня\n/arrived: я на месте\n"
                    "/loaded: загружено\n/delivered [имя получателя]: доставлено\n/problem [что случилось]: сообщить о проблеме\n"
                    "/break: начать перерыв\n/language: LV, RU или EN\n/help: этот список\n"
                    "Фото: отправляйте сюда. Геопозиция: скрепка, Геопозиция, Транслировать геопозицию."),
    "help_admin": ("Бот FleetMind для администратора\n/summary: итоги на сейчас\nВы также получаете ежедневную сводку.\n"
                   "/language: LV, RU или EN\n/help: этот список"),
    "help_new": "Здравствуйте! Получите код на странице водителя FleetMind или у администратора компании и отправьте: /start 12345678",
    "bad_code": "Код не подходит (он действует один раз, 15 минут). Получите новый на странице водителя или у администратора компании.",
    "too_many": "Слишком много неверных кодов. Попробуйте снова через {n} мин.",
    "off": "В вашей компании Telegram выключен. Спросите администратора компании или откройте FleetMind.",
    "connected": "Подключено: {name}.",
    "other_role": "Этот бот для водителей и администратора компании.",
    "no_vehicle": "К вашему аккаунту не привязана машина. Спросите администратора компании.",
    "language": "Выберите язык", "language_set": "Теперь по-русски.",
    "retry": "FleetMind обновляется. Ничего не отправлено, попробуйте чуть позже.",
    "b_job": "Сегодня", "b_arrived": "Я на месте", "b_loaded": "Загружено, еду", "b_delivered": "Сдать груз",
    "b_break": "Начать перерыв", "b_problem": "Сообщить о проблеме", "b_language": "Язык", "b_send": "Отправить",
    "b_cancel": "Отмена", "b_no_name": "Доставлено, без имени", "b_summary": "Итоги на сейчас",
    "done": "Отправлено. Диспетчер в курсе.", "not_now": "Не сейчас: это не подходит к вашему заказу в данный момент.",
    "old_button": "Кнопка старая или уже нажата. Ничего не отправлено. Нажмите более новую или отправьте /job.",
    "late": "Сообщение пришло с опозданием, ничего не отправлено. Посмотрите заказ и отправьте ещё раз.",
    "cancelled": "Отменено.",
    "who_received": "Кто принял? Отправьте имя получателя.",
    "whats_wrong": "Что случилось? Напишите одним сообщением или нажмите «Отправить» без текста.",
    "reported": "Проблема отправлена, помощь в пути.",
    "photo_saved": "Фото отправлено, заказ {job}.", "photo_again": "Это фото уже есть в заказе {job}.",
    "photo_no_job": "Нет заказа, к которому можно добавить фото.", "photo_max": "Не больше {n} фото на заказ.",
    "photo_big": "Фото слишком большое (не больше {n} МБ).", "photo_kind": "Можно отправлять только фото (JPEG, PNG или WebP).",
    "photo_failed": "Фото не отправлено. Отправьте ещё раз.",
    "loc_on": "Трансляция геопозиции включена. Диспетчер видит, где {v}, пока вы её не остановите.",
    "loc_simulation": "Эта компания - симуляция, ваша геопозиция не используется. Трансляцию можно остановить.",
    "loc_tracker": "В {v} уже есть GPS-трекер, ваша геопозиция не используется. Трансляцию можно остановить.",
    "loc_other": "Геопозицию {v} уже передаёт другой телефон, ваша не используется.",
    "loc_static": "Включите трансляцию геопозиции: скрепка, Геопозиция, Транслировать геопозицию.",
    "no_job": "{v}: сейчас нет заказа. Диспетчер скоро пришлёт новый.", "order": "заказ", "urgent": "Срочно",
    "hazmat": "Опасный груз (ADR)", "deadline": "прибыть до", "next": "Дальше", "eta": "Прибытие", "late_min": "мин опоздание",
    "drive_left": "Сегодня осталось вождения", "you_can": "Можно отправить", "on_break": "На перерыве", "h": "ч",
    "stops": {"to_pickup": "Забрать в", "loading": "Забрать в", "to_dropoff": "Доставить в", "unloading": "Доставить в",
              "to_fuel": "Заправка или зарядка", "to_depot": "Назад на базу"},
    "hw": {
        "break_soon": "Перерыв через {t} вождения", "break_now": "Остановитесь на перерыв сейчас",
        "break_over": "Больше 4 ч 30 без перерыва. Остановитесь.",
        "day_extend": "Достигнуто 9 ч. Сегодня можно до 10 ч, иначе отдых сейчас.",
        "day_soon": "Сегодня осталось всего {t} вождения", "day_now": "На сегодня вождение закончено. Ежедневный отдых.",
        "day_over": "Превышено дневное время вождения. Остановитесь.",
        "week_soon": "На этой неделе осталось всего {t} вождения", "week_now": "На этой неделе вождение закончено",
        "week_over": "Превышен недельный лимит 56 ч. Остановитесь.",
        "fortnight_soon": "В двухнедельном лимите (90 ч) осталось всего {t}",
        "fortnight_now": "Достигнут двухнедельный лимит (90 ч)",
        "fortnight_over": "Превышен двухнедельный лимит (90 ч). Остановитесь.",
        "rest_soon": "Начните ежедневный отдых в течение {t}", "rest_over": "Ежедневный отдых просрочен",
        "weekly_rest_soon": "Еженедельный отдых нужен в течение {t}", "weekly_rest_over": "Еженедельный отдых просрочен"},
    "s_title": "Сводка FleetMind за день", "s_delivered": "Доставлено: {n} ({pct}% вовремя, {late} с опозданием)",
    "s_open": "Открытые заказы: {n} ({waiting} ждут машину)", "s_decisions": "Ждут вашего решения: {n}",
    "s_auto": "Решения ИИ без человека: {n}", "s_km": "Пройдено: {n} км", "s_broken": "Сейчас сломаны", "s_none": "нет",
    "s_alerts": "Последние предупреждения", "s_sample": "(Пример: симуляция автопарка)",
}

TEXTS = {"en": EN, "lv": LV, "ru": RU}


def language(code):
    """'lv' | 'ru' | 'en' from Telegram's language_code (an IETF tag such as "lv" or "ru-RU"), or None."""
    code = str(code or "").lower()[:2]
    return code if code in TEXTS else None
