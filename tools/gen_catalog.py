"""Скрипт, которым был сгенерирован исходный app/netcheck/servers.json (для истории и прозрачности).

Источник правды — сам servers.json: его можно править руками, а этот скрипт запускать НЕ нужно
(он перезапишет ручные правки). Здесь видно, откуда взят каждый адрес и как подписаны ориентиры.
После генерации к вариантам добавлялись результаты проверки: python3 tools/verify_remote.py --apply.

Запуск (из папки со снимками SDR): python3 gen_catalog.py sdr730.json sdr570.json > servers.json
"""
import json
import sys

UPDATED = "2026-12-02"

C = {  # city -> (lat, lon)
    "Франкфурт": (50.11, 8.68), "Париж": (48.86, 2.35), "Лондон": (51.51, -0.13), "Стокгольм": (59.33, 18.07),
    "Варшава": (52.23, 21.01), "Мадрид": (40.42, -3.70), "Амстердам": (52.37, 4.90), "Вена": (48.21, 16.37),
    "Милан": (45.46, 9.19), "Цюрих": (47.37, 8.54), "Дублин": (53.35, -6.26), "Бельгия": (50.45, 3.82),
    "Эмсхавен": (53.44, 6.83), "Хамина": (60.57, 27.20), "Берлин": (52.52, 13.40), "Турин": (45.07, 7.69),
    "Арагон": (41.65, -0.88), "Евле": (60.67, 17.14), "Осло": (59.91, 10.75), "Копенгаген": (55.68, 12.57),
    "Стамбул": (41.01, 28.98), "Тель-Авив": (32.09, 34.78), "Бахрейн": (26.23, 50.59), "Дубай": (25.20, 55.27),
    "Фуджейра": (25.12, 56.33), "Доха": (25.29, 51.53), "Даммам": (26.42, 50.09), "Мумбаи": (19.08, 72.88),
    "Ченнаи": (13.08, 80.27), "Вирджиния": (39.04, -77.49), "Огайо": (39.96, -83.00), "Даллас": (32.78, -96.80),
    "Айова": (41.26, -95.86), "Орегон": (45.84, -119.70), "Сев. Калифорния": (37.34, -121.89),
    "Мексика": (20.59, -100.39), "Монреаль": (45.50, -73.57), "Чикаго": (41.88, -87.63),
    "Лос-Анджелес": (34.05, -118.24), "Сиэтл": (47.61, -122.33), "Атланта": (33.75, -84.39),
    "Майами": (25.76, -80.19), "Нью-Йорк": (40.71, -74.01), "Сан-Паулу": (-23.55, -46.63),
    "Сантьяго": (-33.45, -70.67), "Буэнос-Айрес": (-34.60, -58.38), "Лима": (-12.05, -77.04),
    "Токио": (35.68, 139.69), "Осака": (34.69, 135.50), "Сеул": (37.57, 126.98), "Сингапур": (1.35, 103.82),
    "Гонконг": (22.32, 114.17), "Сидней": (-33.87, 151.21), "Мельбурн": (-37.81, 144.96),
    "Йоханнесбург": (-26.20, 28.05), "Кейптаун": (-33.92, 18.42), "Джакарта": (-6.21, 106.85),
    "Тайвань": (24.05, 120.52), "Гуам": (13.44, 144.79), "Торонто": (43.65, -79.38), "Калгари": (51.05, -114.07),
    "Хайдарабад": (17.39, 78.49), "Пуна": (18.52, 73.86), "Ипсвич (Брисбен)": (-27.61, 152.76),
    "Бангкок": (13.76, 100.50), "Куала-Лумпур": (3.14, 101.69), "Нью-Дели": (28.61, 77.21),
    "Пекин": (39.91, 116.38), "Шанхай": (31.2, 121.5), "Чэнду": (30.7, 103.7), "Гуанчжоу": (23.1, 113.3),
    "Лисберг": (39.12, -77.56), "Сан-Хосе": (37.34, -121.89), "Колумбус": (39.96, -83.00),
    "Солт-Лейк-Сити": (40.76, -111.89), "Лас-Вегас": (36.17, -115.14), "Южная Каролина": (33.20, -80.01),
    "Квинси": (47.23, -119.85), "Феникс": (33.45, -112.07), "Сан-Антонио": (29.42, -98.49),
    "Де-Мойн": (41.59, -93.62), "Шайенн": (41.14, -104.82), "Пуне": (18.52, 73.86), "Канберра": (-35.31, 149.12),
    "Окленд": (-36.85, 174.76), "Рио-де-Жанейро": (-22.91, -43.17), "Кверетаро": (20.59, -100.39),
    "Вена/Грац": (48.21, 16.37), "Варшава-2": (52.23, 21.01), "Херцлия": (32.16, 34.84),
}


def city(name):
    lat, lon = C[name]
    return {"lat": lat, "lon": lon}


def icmp():
    return {"type": "icmp"}


def tcp(port):
    return {"type": "tcp", "port": port}


def http(url):
    return {"type": "http", "url": url}


def v(host, kind, methods, label, note=None, vid=None):
    d = {"id": vid or host.split(".")[0], "host": host, "kind": kind, "methods": methods, "label": label}
    if note:
        d["note"] = note
    return d


def region(rid, group, name, cityname, variants, note=None, default=None):
    d = {"id": rid, "group": group, "name": name}
    d.update(city(cityname))
    if note:
        d["note"] = note
    if default is not None:
        d["default"] = default
    d["variants"] = variants
    return d


# ---------------------------------------------------------------- cloud reference endpoints
AWS = {
    # region: (name, city, group)
    "eu-central-1": ("Германия, Франкфурт", "Франкфурт", "eu"),
    "eu-central-2": ("Швейцария, Цюрих", "Цюрих", "eu"),
    "eu-west-1": ("Ирландия, Дублин", "Дублин", "eu"),
    "eu-west-2": ("Великобритания, Лондон", "Лондон", "eu"),
    "eu-west-3": ("Франция, Париж", "Париж", "eu"),
    "eu-north-1": ("Швеция, Стокгольм", "Стокгольм", "eu"),
    "eu-south-1": ("Италия, Милан", "Милан", "eu"),
    "eu-south-2": ("Испания, Арагон", "Арагон", "eu"),
    "il-central-1": ("Израиль, Тель-Авив", "Тель-Авив", "me"),
    "me-south-1": ("Бахрейн", "Бахрейн", "me"),
    "me-central-1": ("ОАЭ", "Дубай", "me"),
    "us-east-1": ("США, Вирджиния", "Вирджиния", "na"),
    "us-east-2": ("США, Огайо", "Огайо", "na"),
    "us-west-1": ("США, Сев. Калифорния", "Сев. Калифорния", "na"),
    "us-west-2": ("США, Орегон", "Орегон", "na"),
    "ca-central-1": ("Канада, Монреаль", "Монреаль", "na"),
    "mx-central-1": ("Мексика, Керетаро", "Кверетаро", "na"),
    "sa-east-1": ("Бразилия, Сан-Паулу", "Сан-Паулу", "sa"),
    "ap-northeast-1": ("Япония, Токио", "Токио", "asia"),
    "ap-northeast-2": ("Южная Корея, Сеул", "Сеул", "asia"),
    "ap-southeast-1": ("Сингапур", "Сингапур", "asia"),
    "ap-south-1": ("Индия, Мумбаи", "Мумбаи", "asia"),
    "ap-east-1": ("Гонконг", "Гонконг", "asia"),
    "ap-southeast-2": ("Австралия, Сидней", "Сидней", "oce"),
    "af-south-1": ("ЮАР, Кейптаун", "Кейптаун", "af"),
}

# Official AWS EC2 reachability-test IPs (answer ICMP); taken from an archived copy of
# ec2-reachability.amazonaws.com and re-verified by ping (see VERIFICATION.md).
EC2_REACH = {
    "us-east-1": "18.204.0.0", "us-east-2": "3.16.0.0", "us-west-1": "13.52.0.0", "us-west-2": "18.236.0.0",
    "eu-west-1": "18.202.0.0", "eu-central-1": "3.120.0.0", "eu-west-2": "3.8.0.0", "eu-west-3": "35.180.0.253",
    "ca-central-1": "35.182.0.251", "ap-northeast-1": "13.112.63.251", "sa-east-1": "18.228.0.0",
    "ap-northeast-2": "13.124.63.251", "ap-southeast-1": "13.228.0.251", "ap-southeast-2": "13.54.63.252",
    "ap-south-1": "13.126.0.252",
}


def aws_variant(reg, kind="cloud", label=None, note=None):
    lbl = label or f"AWS {reg}"
    return v(f"dynamodb.{reg}.amazonaws.com", kind, [tcp(443)], lbl,
             note or "Региональный эндпоинт AWS DynamoDB: TCP-рукопожатие на 443 = задержка до региона.", vid=f"aws-{reg}")


def aws_icmp_variant(reg, kind="cloud"):
    lbl = f"AWS {reg} (EC2 ICMP, ориентир)" if kind == "proxy" else f"AWS {reg} (EC2 ICMP)"
    return v(EC2_REACH[reg], kind, [icmp()], lbl,
             "Официальный адрес AWS для проверки доступности EC2 по ping.", vid=f"aws-icmp-{reg}")


GCP = {
    "europe-central2": ("Польша, Варшава", "Варшава", "eu"),
    "europe-west3": ("Германия, Франкфурт", "Франкфурт", "eu"),
    "europe-west10": ("Германия, Берлин", "Берлин", "eu"),
    "europe-west4": ("Нидерланды, Эмсхавен", "Эмсхавен", "eu"),
    "europe-west1": ("Бельгия", "Бельгия", "eu"),
    "europe-west2": ("Великобритания, Лондон", "Лондон", "eu"),
    "europe-west9": ("Франция, Париж", "Париж", "eu"),
    "europe-west6": ("Швейцария, Цюрих", "Цюрих", "eu"),
    "europe-west8": ("Италия, Милан", "Милан", "eu"),
    "europe-southwest1": ("Испания, Мадрид", "Мадрид", "eu"),
    "europe-north1": ("Финляндия, Хамина", "Хамина", "eu"),
    "me-west1": ("Израиль, Тель-Авив", "Тель-Авив", "me"),
    "us-central1": ("США, Айова", "Айова", "na"),
    "us-east4": ("США, Сев. Вирджиния", "Вирджиния", "na"),
    "southamerica-east1": ("Бразилия, Сан-Паулу", "Сан-Паулу", "sa"),
    "asia-northeast1": ("Япония, Токио", "Токио", "asia"),
    "australia-southeast1": ("Австралия, Сидней", "Сидней", "oce"),
}
GCP_URL = {}  # filled from gcping endpoints file


def gcp_variant(reg, kind="cloud", label=None):
    return v("storage.%s.rep.googleapis.com" % reg, kind, [tcp(443)], label or f"Google Cloud {reg}",
             "Региональный эндпоинт Google Cloud (REP): соединение завершается в самом регионе, "
             "поэтому TCP-рукопожатие на 443 показывает задержку до региона, а не до ближайшего узла Google.",
             vid=f"gcp-{reg}")


AZURE = {
    "polandcentral": ("Польша, Варшава", "Варшава", "eu"),
    "germanywestcentral": ("Германия, Франкфурт", "Франкфурт", "eu"),
    "austriaeast": ("Австрия, Вена", "Вена", "eu"),
    "westeurope": ("Нидерланды, Амстердам", "Амстердам", "eu"),
    "northeurope": ("Ирландия, Дублин", "Дублин", "eu"),
    "francecentral": ("Франция, Париж", "Париж", "eu"),
    "uksouth": ("Великобритания, Лондон", "Лондон", "eu"),
    "swedencentral": ("Швеция, Евле", "Евле", "eu"),
    "italynorth": ("Италия, Милан", "Милан", "eu"),
    "spaincentral": ("Испания, Мадрид", "Мадрид", "eu"),
    "switzerlandnorth": ("Швейцария, Цюрих", "Цюрих", "eu"),
    "norwayeast": ("Норвегия, Осло", "Осло", "eu"),
    "israelcentral": ("Израиль", "Тель-Авив", "me"),
    "uaenorth": ("ОАЭ, Дубай", "Дубай", "me"),
    "qatarcentral": ("Катар, Доха", "Доха", "me"),
    "eastus": ("США, Вирджиния", "Вирджиния", "na"),
    "northcentralus": ("США, Чикаго", "Чикаго", "na"),
    "brazilsouth": ("Бразилия, Сан-Паулу", "Сан-Паулу", "sa"),
    "japaneast": ("Япония, Токио", "Токио", "asia"),
    "southeastasia": ("Сингапур", "Сингапур", "asia"),
    "australiaeast": ("Австралия, Сидней", "Сидней", "oce"),
    "southafricanorth": ("ЮАР, Йоханнесбург", "Йоханнесбург", "af"),
}


AZURE_HOST = {  # регионы без Cognitive Services: эндпоинт Azure Monitor (тоже Traffic Manager → IP региона)
    "austriaeast": "austriaeast.handler.control.monitor.azure.com",
    "israelcentral": "israelcentral.handler.control.monitor.azure.com",
}


def azure_variant(reg, kind="cloud", label=None):
    return v(AZURE_HOST.get(reg, f"{reg}.api.cognitive.microsoft.com"), kind, [tcp(443)], label or f"Azure {reg}",
             "Региональный эндпоинт Azure (Traffic Manager → IP в самом регионе), TCP-рукопожатие на 443.",
             vid=f"azure-{reg}")


def main():
    sdr730 = json.load(open(sys.argv[1]))

    games = []

    # ------------------------------------------------------------------ Fortnite
    F = []

    def fn(rid, group, name, cityname, sub, aws=None, pool=None, extra=None, note=None):
        vs = [v(f"ping-{sub}.ds.on.epicgames.com", "game", [icmp()], f"Epic ping-{sub}",
                "Официальный ping-узел Epic для этого субрегиона (статья поддержки Epic).", vid=f"epic-{sub}")]
        if pool:
            vs.append(v(f"ping-{pool}.ds.on.epicgames.com", "game", [icmp()], f"Epic ping-{pool}",
                        "Узел всего региона подбора матчей; резолвится в те же адреса.", vid=f"epic-{pool}"))
        if aws:
            vs.append(aws_variant(aws, kind="proxy", label=f"AWS {aws} (оценка)",
                                  note=f"Тот же дата-центр AWS ({aws}), где стоят серверы Epic. Это оценка "
                                       "через TCP-рукопожатие, а не сам сервер Fortnite."))
        if extra:
            vs.extend(extra)
        F.append(region(rid, group, name, cityname, vs, note=note))

    fn("de", "eu", "Германия, Франкфурт", "Франкфурт", "de", aws="eu-central-1", note="Регион подбора: Европа")
    fn("fr", "eu", "Франция, Париж", "Париж", "fr", aws="eu-west-3", note="Регион подбора: Европа")
    fn("gb", "eu", "Великобритания, Лондон", "Лондон", "gb", aws="eu-west-2", note="Регион подбора: Европа")
    fn("il", "me", "Израиль, Тель-Авив", "Тель-Авив", "il", aws="il-central-1", note="Регион подбора: Ближний Восток")
    fn("bh", "me", "Бахрейн (AWS)", "Бахрейн", "me", aws="me-south-1", note="Регион подбора: Ближний Восток")
    fn("bah", "me", "Ближний Восток (Google Cloud)", "Даммам", "bah",
       note="Регион подбора: Ближний Восток. Узел ping-bah находится в Google Cloud; точный город Epic не указывает.")
    fn("mum", "me", "Индия, Мумбаи", "Мумбаи", "mum", aws="ap-south-1", note="Epic относит Мумбаи к региону Ближний Восток")
    fn("va", "na", "США Восток, Вирджиния", "Вирджиния", "va", aws="us-east-1", note="Регион подбора: NA-East")
    fn("oh", "na", "США Восток, Огайо", "Огайо", "oh", aws="us-east-2", note="Регион подбора: NA-East")
    fn("tx", "na", "США Центр, Техас (Даллас)", "Даллас", "tx", pool="nac",
       note="Регион подбора: NA-Central. AWS Local Zone в Далласе — отдельного эндпоинта для оценки нет.")
    fn("ia", "na", "США Центр, Айова", "Айова", "ia",
       extra=[gcp_variant("us-central1", kind="proxy", label="Google Cloud us-central1 (оценка)")],
       note="Регион подбора: NA-Central (Google Cloud)")
    fn("or", "na", "США Запад, Орегон", "Орегон", "or", aws="us-west-2", note="Регион подбора: NA-West")
    fn("ncal", "na", "США Запад, Сев. Калифорния", "Сев. Калифорния", "ncal", aws="us-west-1", note="Регион подбора: NA-West")
    fn("mx", "na", "Мексика", "Кверетаро", "mx", note="Регион подбора: NA-Central/NA-West (AWS mx-central-1)")
    fn("br", "sa", "Бразилия, Сан-Паулу", "Сан-Паулу", "sao", pool="br", aws="sa-east-1", note="Регион подбора: Бразилия")
    fn("jp", "asia", "Япония, Токио", "Токио", "tok", pool="asia", aws="ap-northeast-1", note="Регион подбора: Азия")
    fn("au", "oce", "Австралия, Сидней", "Сидней", "syd", pool="oce", aws="ap-southeast-2", note="Регион подбора: Океания")
    games.append({
        "id": "fortnite", "tolerance": "competitive", "name": "Fortnite", "publisher": "Epic Games", "category": "game", "default": True,
        "source": "Epic Games Help: «Fortnite latency and ping troubleshooting» — список ping-узлов по субрегионам",
        "note": "Epic сама советует проверять пинг по ICMP до этих узлов. Игровой трафик идёт по UDP, "
                "поэтому ICMP — хороший, но не идеальный ориентир. Вторая строка — тот же дата-центр AWS по TCP.",
        "regions": F,
    })

    # ------------------------------------------------------------------ Valve (dynamic)
    games.append({
        "id": "cs2", "tolerance": "competitive", "name": "Counter-Strike 2", "publisher": "Valve", "category": "game", "default": True,
        "dynamic": {"type": "steam_sdr", "appid": 730},
        "source": "Официальный конфиг Steam Datagram Relay: api.steampowered.com/ISteamApps/GetSDRConfig/v1/?appid=730",
        "note": "Игровой трафик CS2 идёт через ретрансляторы Valve (SDR). Список загружается при запуске; "
                "если сети нет — используется сохранённая копия.",
        "regions": [],
    })
    games.append({
        "id": "dota2", "tolerance": "moba", "name": "Dota 2", "publisher": "Valve", "category": "game", "default": True,
        "dynamic": {"type": "steam_sdr", "appid": 570},
        "source": "Официальный конфиг Steam Datagram Relay: api.steampowered.com/ISteamApps/GetSDRConfig/v1/?appid=570",
        "note": "Dota 2 использует ту же сеть ретрансляторов Valve, что и CS2.",
        "regions": [],
    })

    # ------------------------------------------------------------------ Riot
    RIOT_NOTE = "Адрес сети Riot Direct (AS6507). При проверке 02.12.2026 Riot не отвечал на ping ни из Киева, ни из Амстердама."
    LOL = [
        region("euw", "eu", "EU West (Амстердам)", "Амстердам", [
            azure_variant("westeurope", "proxy", "Azure westeurope, Амстердам (ориентир)"),
            v("104.160.141.3", "game", [icmp()], "Riot EUW 104.160.141.3", RIOT_NOTE, vid="riot-euw"),
        ], note="Игровые серверы EUW и EUNE находятся в Амстердаме"),
        region("eune", "eu", "EU Nordic & East (Амстердам)", "Амстердам", [
            azure_variant("westeurope", "proxy", "Azure westeurope, Амстердам (ориентир)"),
            v("104.160.142.3", "game", [icmp()], "Riot EUNE 104.160.142.3", RIOT_NOTE, vid="riot-eune"),
        ]),
        region("na", "na", "North America (Чикаго)", "Чикаго", [
            azure_variant("northcentralus", "proxy", "Azure northcentralus, Чикаго (ориентир)")]),
        region("br", "sa", "Brazil (Сан-Паулу)", "Сан-Паулу", [
            aws_variant("sa-east-1", "proxy", "AWS sa-east-1, Сан-Паулу (ориентир)")]),
        region("oce", "oce", "Oceania (Сидней)", "Сидней", [
            aws_variant("ap-southeast-2", "proxy", "AWS ap-southeast-2, Сидней (ориентир)")]),
    ]
    games.append({
        "id": "lol", "tolerance": "moba", "name": "League of Legends", "publisher": "Riot Games", "category": "game", "default": True,
        "proxy_only": True,
        "source": "Города серверов — из объявлений Riot (EUW/EUNE — Амстердам, NA — Чикаго). Адреса сети Riot "
                  "(AS6507) проверены: на ping не отвечают.",
        "note": "Сеть Riot не отвечает на ICMP (проверено 02.12.2026 с проб в Киеве и Амстердаме), а TCP-портов у игровых "
                "серверов нет. Поэтому основной замер — до дата-центра в том же городе (ориентир). Адрес Riot оставлен "
                "второй строкой: если у вас он ответит, вы увидите и его.",
        "regions": LOL,
    })

    VAL_NOTE = ("Riot не публикует адреса игровых серверов Valorant (используются AWS Outposts и anycast-адреса). "
                "Поэтому показан пинг до облачного дата-центра в том же городе — это ОРИЕНТИР, а не сервер игры.")
    VAL = [
        region("fra", "eu", "Франкфурт", "Франкфурт", [aws_variant("eu-central-1", "proxy", "AWS eu-central-1 (ориентир)"),
                                                     aws_icmp_variant("eu-central-1", "proxy")]),
        region("par", "eu", "Париж", "Париж", [aws_variant("eu-west-3", "proxy", "AWS eu-west-3 (ориентир)"),
                                             aws_icmp_variant("eu-west-3", "proxy")]),
        region("lon", "eu", "Лондон", "Лондон", [aws_variant("eu-west-2", "proxy", "AWS eu-west-2 (ориентир)"),
                                               aws_icmp_variant("eu-west-2", "proxy")]),
        region("sto", "eu", "Стокгольм", "Стокгольм", [aws_variant("eu-north-1", "proxy", "AWS eu-north-1 (ориентир)")]),
        region("waw", "eu", "Варшава", "Варшава", [azure_variant("polandcentral", "proxy", "Azure polandcentral (ориентир)"),
                                                 gcp_variant("europe-central2", "proxy", "Google Cloud europe-central2 (ориентир)")]),
        region("mad", "eu", "Мадрид", "Мадрид", [azure_variant("spaincentral", "proxy", "Azure spaincentral (ориентир)"),
                                               gcp_variant("europe-southwest1", "proxy", "Google Cloud europe-southwest1 (ориентир)")]),
        region("tlv", "me", "Тель-Авив", "Тель-Авив", [aws_variant("il-central-1", "proxy", "AWS il-central-1 (ориентир)")]),
        region("ash", "na", "США, Вирджиния", "Вирджиния", [aws_variant("us-east-1", "proxy", "AWS us-east-1 (ориентир)")]),
    ]
    games.append({
        "id": "valorant", "tolerance": "competitive", "name": "Valorant", "publisher": "Riot Games", "category": "game", "default": True,
        "proxy_only": True,
        "source": "Города серверов — по открытым данным и обзорам; адресов нет, поэтому только ориентиры.",
        "note": VAL_NOTE, "regions": VAL,
    })

    # ------------------------------------------------------------------ Blizzard
    BLZ_NOTE = ("Тестовые адреса из статей поддержки Blizzard (Running PingPlotter / WinMTR). Blizzard предупреждает, "
                "что ICMP в их сети обрабатывается с низким приоритетом, а адреса со временем меняются.")
    OW = [
        region("eu1", "eu", "Европа (Нидерланды) — адрес 1", "Амстердам", [
            v("185.60.112.157", "game", [icmp()], "Blizzard EU 185.60.112.157", BLZ_NOTE, vid="blz-eu1")],
            note="По пингу с проб: ~4 мс из Амстердама, ~7 мс из Франкфурта"),
        region("eu2", "eu", "Европа (Нидерланды) — адрес 2", "Амстердам", [
            v("185.60.112.158", "game", [icmp()], "Blizzard EU 185.60.112.158", BLZ_NOTE, vid="blz-eu2")]),
        region("eu-login", "eu", "Европа — вход Battle.net", "Эмсхавен", [
            v("eu.actual.battle.net", "login", [tcp(1119)], "Battle.net EU (вход), TCP 1119",
              "Сервер входа Battle.net для Европы (Google Cloud, Нидерланды). Не матч.", vid="bnet-eu")]),
        region("us-central", "na", "США Центр", "Чикаго", [
            v("24.105.62.129", "game", [icmp()], "Blizzard US Central 24.105.62.129", BLZ_NOTE, vid="blz-usc")]),
    ]
    games.append({
        "id": "overwatch2", "tolerance": "competitive", "name": "Overwatch 2", "publisher": "Blizzard", "category": "game", "default": True,
        "source": "Blizzard Support: «Running PingPlotter», «Running WinMTR» (адреса для проверки сети). "
                  "185.60.114.159 и 24.105.30.129 из этих статей при проверке не ответили и исключены.",
        "note": BLZ_NOTE, "regions": OW,
    })
    WOW = [
        region("eu", "eu", "Европа (Амстердам)", "Амстердам", [
            v("europe.battle.net", "game", [icmp()], "europe.battle.net",
              "Адрес Европы из статьи Blizzard «Running a Traceroute»; город подтверждён (1,6 мс с пробы в Амстердаме).",
              vid="wow-eu"),
            v("185.60.112.157", "game", [icmp()], "Blizzard EU 185.60.112.157", BLZ_NOTE, vid="blz-eu1")]),
        region("eu-login", "eu", "Европа — вход Battle.net", "Эмсхавен", [
            v("eu.actual.battle.net", "login", [tcp(1119)], "Battle.net EU (вход), TCP 1119",
              "Сервер входа Battle.net для Европы (Google Cloud, Нидерланды). Не игровой мир.", vid="bnet-eu")]),
        region("us", "na", "Америка", "Чикаго", [
            v("137.221.105.2", "game", [icmp()], "Blizzard Americas 137.221.105.2",
              "Адрес Америки из статьи Blizzard «Running a Traceroute».", vid="wow-us")]),
    ]
    games.append({
        "id": "wow", "tolerance": "casual", "name": "World of Warcraft", "publisher": "Blizzard", "category": "game", "default": True,
        "source": "Blizzard Support: «Running a Traceroute» (адреса для проверки сети по регионам)",
        "note": BLZ_NOTE, "regions": WOW,
    })

    # ------------------------------------------------------------------ EA / Activision / Psyonix / Krafton (proxies)
    APEX = [
        region("bel", "eu", "Бельгия (GCE)", "Бельгия", [gcp_variant("europe-west1", "proxy", "Google Cloud europe-west1 (ориентир)")],
               note="В игре: «Belgium – GCE 1/2/3» — дата-центр Google Cloud в Бельгии"),
        region("fra", "eu", "Франкфурт", "Франкфурт", [aws_variant("eu-central-1", "proxy", "AWS eu-central-1 (ориентир)"),
                                                     gcp_variant("europe-west3", "proxy", "Google Cloud europe-west3 (ориентир)")],
               note="В игре: «Frankfurt 1/2» — провайдер не раскрыт"),
        region("ams", "eu", "Амстердам", "Амстердам", [azure_variant("westeurope", "proxy", "Azure westeurope (ориентир)")]),
        region("lon", "eu", "Лондон", "Лондон", [aws_variant("eu-west-2", "proxy", "AWS eu-west-2 (ориентир)")]),
    ]
    games.append({
        "id": "apex", "tolerance": "competitive", "name": "Apex Legends", "publisher": "EA / Respawn", "category": "game", "default": True,
        "proxy_only": True,
        "source": "Названия дата-центров из внутриигрового списка (по открытым источникам). Адресов нет.",
        "note": "EA не публикует адреса серверов Apex. Показан пинг до облачного дата-центра в том же городе — ориентир.",
        "regions": APEX,
    })
    COD = [
        region("lon", "eu", "Лондон", "Лондон", [aws_variant("eu-west-2", "proxy", "AWS eu-west-2 (ориентир)"),
                                               azure_variant("uksouth", "proxy", "Azure uksouth (ориентир)")]),
        region("fra", "eu", "Франкфурт", "Франкфурт", [aws_variant("eu-central-1", "proxy", "AWS eu-central-1 (ориентир)"),
                                                     azure_variant("germanywestcentral", "proxy", "Azure germanywestcentral (ориентир)")]),
    ]
    games.append({
        "id": "cod", "tolerance": "competitive", "name": "Call of Duty", "publisher": "Activision", "category": "game", "default": True,
        "proxy_only": True,
        "source": "Activision не публикует адреса. Сторонние сервисы называют европейские регионы Лондон и Франкфурт "
                  "на AWS/Azure (Demonware).",
        "note": "Только ориентир: пинг до облачных дата-центров AWS/Azure в городах европейских регионов CoD.",
        "regions": COD,
    })
    RL = [
        region("eu-fra", "eu", "Европа — Франкфурт", "Франкфурт", [aws_variant("eu-central-1", "proxy", "AWS eu-central-1 (ориентир)")]),
        region("eu-ams", "eu", "Европа — Амстердам", "Амстердам", [azure_variant("westeurope", "proxy", "Azure westeurope (ориентир)")]),
        region("use", "na", "US-East — Вирджиния", "Вирджиния", [aws_variant("us-east-1", "proxy", "AWS us-east-1 (ориентир)")]),
    ]
    games.append({
        "id": "rocketleague", "tolerance": "competitive", "name": "Rocket League", "publisher": "Psyonix / Epic", "category": "game", "default": True,
        "proxy_only": True,
        "source": "i3D.net сообщает, что хостит Rocket League с запуска; адреса и города серверов не опубликованы.",
        "note": "Только ориентир: пинг до крупных узлов в регионе. Реальный пинг в игре может отличаться.",
        "regions": RL,
    })
    PUBG = [
        region("eu", "eu", "Европа — Франкфурт", "Франкфурт", [aws_variant("eu-central-1", "proxy", "AWS eu-central-1 (ориентир)")]),
        region("eu-lon", "eu", "Европа — Лондон", "Лондон", [azure_variant("uksouth", "proxy", "Azure uksouth (ориентир)")]),
    ]
    games.append({
        "id": "pubg", "tolerance": "competitive", "name": "PUBG: Battlegrounds", "publisher": "Krafton", "category": "game", "default": True,
        "proxy_only": True,
        "source": "По открытым данным PC-версия работает на AWS, часть мощностей — Azure и Multiplay. Адресов нет.",
        "note": "Только ориентир: пинг до облачных дата-центров в Европе.",
        "regions": PUBG,
    })

    # ------------------------------------------------------------------ Minecraft Hypixel
    games.append({
        "id": "hypixel", "tolerance": "casual", "name": "Minecraft (Hypixel)", "publisher": "Hypixel", "category": "game", "default": True,
        "source": "mc.hypixel.net — публичный адрес сервера",
        "note": "mc.hypixel.net стоит за Cloudflare Spectrum (anycast): ICMP и TCP-рукопожатие показывают задержку до "
                "ближайшего узла Cloudflare. Настоящий путь до Hypixel (Северная Америка) меряет только Minecraft "
                "status-ping — он и считается основным.",
        "regions": [region("na", "na", "Hypixel (Северная Америка)", "Чикаго", [
            v("mc.hypixel.net", "game", [{"type": "mc", "port": 25565}, tcp(25565), icmp()], "mc.hypixel.net:25565",
              "Основной метод — Minecraft status-ping (через прокси до самого сервера).", vid="hypixel")])],
    })

    # ------------------------------------------------------------------ Roblox
    RBX_NOTE = ("Адрес игрового сервера Roblox (AS22697) по таблице датацентров RoSeal. Игровые серверы Roblox работают "
                "по UDP и при проверке 02.12.2026 на ping не ответили — поэтому первой строкой идёт ориентир.")
    RBX = [
        region("fra", "eu", "Германия, Франкфурт", "Франкфурт", [
            aws_variant("eu-central-1", "proxy", "AWS eu-central-1, Франкфурт (ориентир)"),
            v("128.116.44.33", "game", [icmp()], "Roblox 128.116.44.33", RBX_NOTE, vid="rbx-fra1")]),
        region("ams", "eu", "Нидерланды, Амстердам", "Амстердам", [
            azure_variant("westeurope", "proxy", "Azure westeurope, Амстердам (ориентир)"),
            v("128.116.21.33", "game", [icmp()], "Roblox 128.116.21.33", RBX_NOTE, vid="rbx-ams")]),
        region("lon", "eu", "Великобритания, Лондон", "Лондон", [
            aws_variant("eu-west-2", "proxy", "AWS eu-west-2, Лондон (ориентир)"),
            v("128.116.33.33", "game", [icmp()], "Roblox 128.116.33.33", RBX_NOTE, vid="rbx-lon1")]),
        region("par", "eu", "Франция, Париж", "Париж", [
            aws_variant("eu-west-3", "proxy", "AWS eu-west-3, Париж (ориентир)"),
            v("128.116.13.33", "game", [icmp()], "Roblox 128.116.13.33", RBX_NOTE, vid="rbx-par")]),
        region("ash", "na", "США, Вирджиния", "Лисберг", [
            aws_variant("us-east-1", "proxy", "AWS us-east-1, Вирджиния (ориентир)"),
            v("128.116.53.33", "game", [icmp()], "Roblox 128.116.53.33", RBX_NOTE, vid="rbx-ash")]),
        region("chi", "na", "США, Чикаго", "Чикаго", [
            azure_variant("northcentralus", "proxy", "Azure northcentralus, Чикаго (ориентир)"),
            v("128.116.48.33", "game", [icmp()], "Roblox 128.116.48.33", RBX_NOTE, vid="rbx-chi")]),
        region("tyo", "asia", "Япония, Токио", "Токио", [
            aws_variant("ap-northeast-1", "proxy", "AWS ap-northeast-1, Токио (ориентир)"),
            v("128.116.55.33", "game", [icmp()], "Roblox 128.116.55.33", RBX_NOTE, vid="rbx-tyo")]),
        region("sgp", "asia", "Сингапур", "Сингапур", [
            aws_variant("ap-southeast-1", "proxy", "AWS ap-southeast-1, Сингапур (ориентир)"),
            v("128.116.50.33", "game", [icmp()], "Roblox 128.116.50.33", RBX_NOTE, vid="rbx-sgp")]),
    ]
    games.append({
        "id": "roblox", "tolerance": "casual", "name": "Roblox", "publisher": "Roblox", "category": "game", "default": True,
        "proxy_only": True,
        "source": "Таблица датацентров RoSeal (github.com/RoSeal-Extension/Data, v2/grouped-datacenters.json). "
                  "Сами серверы на ping/TCP не отвечают (проверено), поэтому основной замер — ориентир по городу.",
        "note": "Roblox выбирает сервер сам; здесь — пинг до дата-центра в том же городе. Адрес сервера Roblox "
                "оставлен второй строкой на случай, если из вашей сети он ответит.",
        "regions": RBX,
    })

    # ------------------------------------------------------------------ Supercell
    SC_NOTE = ("Supercell держит лобби/игровые серверы в одном регионе AWS для всех игроков мира (DNS отдаёт одни и те же "
               "адреса независимо от страны). Меряется TCP-рукопожатие на порт 9339 — именно его использует игра.")
    games.append({
        "id": "brawlstars", "tolerance": "casual", "name": "Brawl Stars", "publisher": "Supercell", "category": "game", "default": True,
        "source": "game.brawlstarsgame.com:9339 (адрес, к которому подключается игра)",
        "note": SC_NOTE + " Бои в реальном времени могут идти через отдельные серверы, адреса которых не публикуются.",
        "regions": [region("global", "na", "США, Орегон (AWS us-west-2)", "Орегон", [
            v("game.brawlstarsgame.com", "login", [tcp(9339)], "game.brawlstarsgame.com:9339", "Лобби Brawl Stars", vid="bs")])],
    })
    games.append({
        "id": "clashroyale", "tolerance": "casual", "name": "Clash Royale", "publisher": "Supercell", "category": "game", "default": True,
        "source": "game.clashroyaleapp.com:9339",
        "note": SC_NOTE,
        "regions": [region("global", "na", "США, Орегон (AWS us-west-2)", "Орегон", [
            v("game.clashroyaleapp.com", "login", [tcp(9339)], "game.clashroyaleapp.com:9339", "Сервер Clash Royale", vid="cr")])],
    })
    games.append({
        "id": "clashofclans", "tolerance": "async", "name": "Clash of Clans", "publisher": "Supercell", "category": "game", "default": True,
        "source": "gamea.clashofclans.com:9339",
        "note": SC_NOTE + " В Clash of Clans весь игровой процесс идёт через этот сервер.",
        "regions": [region("global", "na", "США, Вирджиния (AWS us-east-1)", "Вирджиния", [
            v("gamea.clashofclans.com", "game", [tcp(9339)], "gamea.clashofclans.com:9339", "Сервер Clash of Clans", vid="coc")])],
    })

    # ------------------------------------------------------------------ Clouds
    aws_regions = []
    for reg, (name, cityname, group) in AWS.items():
        vs = [aws_variant(reg)]
        if reg in EC2_REACH:
            vs.append(aws_icmp_variant(reg))
        aws_regions.append(region(reg, group, name, cityname, vs))
    games.append({
        "id": "aws", "name": "AWS", "publisher": "Amazon Web Services", "category": "cloud", "default": True,
        "source": "Официальные региональные эндпоинты DynamoDB и адреса ec2-reachability.amazonaws.com",
        "note": "Многие игры (Fortnite, Valorant, PUBG, Supercell) работают в AWS — это хороший ориентир.",
        "regions": aws_regions,
    })
    gcp_regions = [region(reg, g, name, cityname, [gcp_variant(reg)]) for reg, (name, cityname, g) in GCP.items()]
    games.append({
        "id": "gcp", "name": "Google Cloud", "publisher": "Google", "category": "cloud", "default": True,
        "source": "Региональные эндпоинты Google Cloud (storage.<регион>.rep.googleapis.com)",
        "note": "Обычные адреса Google отвечают из ближайшей точки присутствия; региональные (REP) — из самого региона. "
                "Город подтверждён пингом с проб во Франкфурте и Варшаве (≈2 мс).",
        "regions": gcp_regions,
    })
    az_regions = [region(reg, g, name, cityname, [azure_variant(reg)]) for reg, (name, cityname, g) in AZURE.items()]
    games.append({
        "id": "azure", "name": "Microsoft Azure", "publisher": "Microsoft", "category": "cloud", "default": True,
        "source": "Региональные эндпоинты Azure Cognitive Services (<регион>.api.cognitive.microsoft.com)",
        "note": "Azure часто не отвечает на ICMP, поэтому меряется TCP-рукопожатие на 443.",
        "regions": az_regions,
    })

    doc = {
        "schema": 1,
        "updated": UPDATED,
        "home": {"name": "Центральная Европа", "lat": 50.0, "lon": 15.0},
        "groups": [
            {"id": "eu", "name": "Европа"}, {"id": "me", "name": "Ближний Восток"},
            {"id": "na", "name": "Северная Америка"}, {"id": "sa", "name": "Южная Америка"},
            {"id": "asia", "name": "Азия"}, {"id": "oce", "name": "Океания"}, {"id": "af", "name": "Африка"},
            {"id": "cn", "name": "Китай"},
        ],
        "tolerances": {
            "competitive": "Шутеры и соревновательные игры: хорошо до 60 мс",
            "moba": "MOBA: хорошо до 80 мс",
            "casual": "MMO, песочницы, мобильные: хорошо до 100 мс",
            "async": "Асинхронные игры: задержка почти не важна",
        },
        "kinds": {
            "game": "Игровой сервер или официальный ping-узел игры",
            "relay": "Ретранслятор игрового трафика (Valve SDR)",
            "login": "Сервер входа или лобби — не сервер матча",
            "proxy": "Ориентир: дата-центр в том же городе, не сервер игры",
            "cloud": "Облачный регион",
        },
        "games": games,
    }
    json.dump(doc, sys.stdout, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
