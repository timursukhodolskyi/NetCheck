# Проверка адресов игровых серверов

Сгенерировано `tools/verify_remote.py --report` 2026-12-02. Пересобрать: `python3 tools/verify_remote.py` (новые замеры) → `--apply` (записать в servers.json) → `--report`.

## Как проверялось

1. **DNS** — запрос через DNS-over-HTTPS (dns.google): имя должно резолвиться.
2. **Владелец IP** — BGP-данные Team Cymru: адрес действительно принадлежит Epic/AWS, Valve, Riot, Blizzard, Roblox и т. д.
3. **Доступность** — реальные замеры [Globalping](https://globalping.io) с одной и той же пробы (**Kyiv, UA (AS48693 Rices Privately owned enterprise)**): 4 пакета ICMP или 4 TCP-рукопожатия на нужный порт.
4. **Город** — для части адресов пинг с пробы в заявленном городе: единицы миллисекунд подтверждают расположение.

Итого вариантов адресов: отвечают — **163**, не ответили — **13**; ретрансляторы Valve: отвечают **44** из **45** POP.

## Сводка по играм

| Игра | Регионов | Адресов отвечают | Не ответили | Что меряется |
|---|---|---|---|---|
| Fortnite | 17 | 33 | 2 | сервер игры + ориентир |
| Counter-Strike 2 / Dota 2 (Valve SDR) | 45 POP | 44 | 1 | ретрансляторы Valve |
| League of Legends | 5 | 5 | 2 | только ориентиры |
| Valorant | 8 | 13 | 0 | только ориентиры |
| Overwatch 2 | 4 | 4 | 0 | сервер игры |
| World of Warcraft | 3 | 4 | 0 | сервер игры |
| Apex Legends | 4 | 5 | 0 | только ориентиры |
| Call of Duty | 2 | 4 | 0 | только ориентиры |
| Rocket League | 3 | 3 | 0 | только ориентиры |
| PUBG: Battlegrounds | 2 | 2 | 0 | только ориентиры |
| Minecraft (Hypixel) | 1 | 1 | 0 | сервер игры |
| Roblox | 8 | 8 | 8 | только ориентиры |
| Brawl Stars | 1 | 1 | 0 | вход/лобби |
| Clash Royale | 1 | 1 | 0 | вход/лобби |
| Clash of Clans | 1 | 1 | 0 | сервер игры |
| AWS | 25 | 39 | 1 | облако |
| Google Cloud | 17 | 17 | 0 | облако |
| Microsoft Azure | 22 | 22 | 0 | облако |

## Что не ответило и почему

* **League of Legends (Riot, AS6507)** — сеть Riot не отвечает на ICMP (проверено и с пробы в Амстердаме, где стоят серверы EUW/EUNE; не ответили и соседние адреса). Игровые серверы работают по UDP, TCP-портов нет. Поэтому для LoL основной замер — ориентир по дата-центру в том же городе, а адрес Riot оставлен второй строкой.
* **Roblox (AS22697)** — игровые серверы работают только по UDP и не отвечают ни на ping, ни на TCP. Тоже ориентир по городу.
* **AWS Бахрейн (me-south-1)** — на момент проверки не отвечали ни ping-узел Epic, ни региональный эндпоинт AWS. Оставлены: если регион снова заработает, приложение это покажет.
* **Blizzard 185.60.114.159 и 24.105.30.129** из статей поддержки — не ответили, в список не включены.
* **Сервер входа LoL `prod.euw1.lol.riotgames.com`** — на TCP 443 не ответил, исключён.
* **Китайские POP Valve** (Perfect World) — частично не отвечают из Украины; по умолчанию не выбраны.
* **Google Cloud через gcping** — проект gcping больше не публикует свои эндпоинты (`/api/endpoints` пустой), поэтому вместо него используются региональные эндпоинты Google `storage.<регион>.rep.googleapis.com` (проверены).
* **Azure через AzureSpeed** — их хранилища удалены (NXDOMAIN у Azure DNS); вместо них — региональные эндпоинты Azure Cognitive Services / Azure Monitor (проверены).

## Проверка городов

| Адрес | Проверяемый город | Проба | RTT | Вывод |
|---|---|---|---|---|
| `104.160.141.3` | Амстердам | Amsterdam, NL | — | не отвечает на ping — город не проверить |
| `104.160.142.3` | Амстердам | Amsterdam, NL | — | не отвечает на ping — город не проверить |
| `128.116.13.33` | Париж | Paris, FR | — | не отвечает на ping — город не проверить |
| `128.116.21.33` | Амстердам | Amsterdam, NL | — | не отвечает на ping — город не проверить |
| `128.116.31.33` | Лондон | London, GB | — | не отвечает на ping — город не проверить |
| `128.116.33.33` | Лондон | London, GB | — | не отвечает на ping — город не проверить |
| `128.116.44.33` | Франкфурт | Frankfurt, DE | — | не отвечает на ping — город не проверить |
| `128.116.5.33` | Франкфурт | Frankfurt, DE | — | не отвечает на ping — город не проверить |
| `185.60.112.157` | Амстердам | Amsterdam, NL | 4.2 мс | близко, но не в этом городе |
| `185.60.112.157` | Франкфурт | Frankfurt, DE | 6.9 мс | близко, но не в этом городе |
| `185.60.112.157` | Париж | Paris, FR | 12.4 мс | не в этом городе |
| `185.60.114.159` | Франкфурт | Frankfurt, DE | — | не отвечает на ping — город не проверить |
| `europe.battle.net` | Амстердам | Amsterdam, NL | 1.6 мс | подтверждено |
| `europe.battle.net` | Франкфурт | Frankfurt, DE | 6.5 мс | близко, но не в этом городе |
| `europe.battle.net` | Париж | Paris, FR | 13.3 мс | не в этом городе |
| `storage.europe-central2.rep.googleapis.com` | Варшава | Warsaw, PL | 1.9 мс | подтверждено |
| `storage.europe-west3.rep.googleapis.com` | Франкфурт | Frankfurt, DE | 1.8 мс | подтверждено |

Итог: тестовые адреса Blizzard EU и europe.battle.net находятся в Нидерландах (1,6 мс из Амстердама), а не в Париже; регионы в списке подписаны соответственно. Региональные эндпоинты Google Cloud подтверждены в Варшаве и Франкфурте.

## Fortnite

| | Регион | Адрес | Тип | IP | Владелец | Замер | Город |
|---|---|---|---|---|---|---|---|
| ✅ | Германия, Франкфурт | `ping-de.ds.on.epicgames.com` | игровой | 3.66.90.156 | AS16509 AMAZON-02 | ICMP: 32.9 мс |  |
| ✅ | Германия, Франкфурт | `dynamodb.eu-central-1.amazonaws.com` | ориентир | 35.71.105.101 | AS16509 AMAZON-02 | TCP 443: 34.0 мс |  |
| ✅ | Франция, Париж | `ping-fr.ds.on.epicgames.com` | игровой | 15.236.8.96 | AS16509 AMAZON-02 | ICMP: 45.2 мс |  |
| ✅ | Франция, Париж | `dynamodb.eu-west-3.amazonaws.com` | ориентир | 35.71.101.101 | AS16509 AMAZON-02 | TCP 443: 41.8 мс |  |
| ✅ | Великобритания, Лондон | `ping-gb.ds.on.epicgames.com` | игровой | 18.133.162.190 | AS16509 AMAZON-02 | ICMP: 38.0 мс |  |
| ✅ | Великобритания, Лондон | `dynamodb.eu-west-2.amazonaws.com` | ориентир | 35.71.111.129 | AS16509 AMAZON-02 | TCP 443: 42.0 мс |  |
| ✅ | Израиль, Тель-Авив | `ping-il.ds.on.epicgames.com` | игровой | 51.84.121.221 | AS16509 AMAZON-02 | ICMP: 84.9 мс |  |
| ✅ | Израиль, Тель-Авив | `dynamodb.il-central-1.amazonaws.com` | ориентир | 35.71.122.0 | AS16509 AMAZON-02 | TCP 443: 86.1 мс |  |
| ⚠️ | Бахрейн (AWS) | `ping-me.ds.on.epicgames.com` | игровой | 15.184.13.1 | AS16509 AMAZON-02 | ICMP: не ответил |  |
| ⚠️ | Бахрейн (AWS) | `dynamodb.me-south-1.amazonaws.com` | ориентир | 35.71.99.101 | AS16509 AMAZON-02 | TCP 443: не ответил |  |
| ✅ | Ближний Восток (Google Cloud) | `ping-bah.ds.on.epicgames.com` | игровой | 34.18.144.86 | AS396982 GOOGLE-CLOUD-PLATFORM | ICMP: 136.1 мс |  |
| ✅ | Индия, Мумбаи | `ping-mum.ds.on.epicgames.com` | игровой | 13.234.252.166 | AS16509 AMAZON-02 | ICMP: 189.0 мс |  |
| ✅ | Индия, Мумбаи | `dynamodb.ap-south-1.amazonaws.com` | ориентир | 35.71.100.110 | AS16509 AMAZON-02 | TCP 443: 190.1 мс |  |
| ✅ | США Восток, Вирджиния | `ping-va.ds.on.epicgames.com` | игровой | 44.192.142.31 | AS14618 AMAZON-AES | ICMP: 123.7 мс |  |
| ✅ | США Восток, Вирджиния | `dynamodb.us-east-1.amazonaws.com` | ориентир | 3.218.181.11 | AS14618 AMAZON-AES | TCP 443: 126.5 мс |  |
| ✅ | США Восток, Огайо | `ping-oh.ds.on.epicgames.com` | игровой | 3.129.132.114 | AS16509 AMAZON-02 | ICMP: 129.9 мс |  |
| ✅ | США Восток, Огайо | `dynamodb.us-east-2.amazonaws.com` | ориентир | 35.71.102.109 | AS16509 AMAZON-02 | TCP 443: 130.1 мс |  |
| ✅ | США Центр, Техас (Даллас) | `ping-tx.ds.on.epicgames.com` | игровой | 18.88.1.178 | AS16509 AMAZON-02 | ICMP: 147.0 мс |  |
| ✅ | США Центр, Техас (Даллас) | `ping-nac.ds.on.epicgames.com` | игровой | 18.88.1.174 | AS16509 AMAZON-02 | ICMP: 146.7 мс |  |
| ✅ | США Центр, Айова | `ping-ia.ds.on.epicgames.com` | игровой | 34.135.129.44 | AS396982 GOOGLE-CLOUD-PLATFORM | ICMP: 148.2 мс |  |
| ✅ | США Центр, Айова | `storage.us-central1.rep.googleapis.com` | ориентир | 34.1.71.152 | AS15169 GOOGLE | TCP 443: 141.4 мс |  |
| ✅ | США Запад, Орегон | `ping-or.ds.on.epicgames.com` | игровой | 44.230.113.121 | AS16509 AMAZON-02 | ICMP: 172.7 мс |  |
| ✅ | США Запад, Орегон | `dynamodb.us-west-2.amazonaws.com` | ориентир | 35.71.65.126 | AS16509 AMAZON-02 | TCP 443: 174.6 мс |  |
| ✅ | США Запад, Сев. Калифорния | `ping-ncal.ds.on.epicgames.com` | игровой | 3.101.95.110 | AS16509 AMAZON-02 | ICMP: 182.5 мс |  |
| ✅ | США Запад, Сев. Калифорния | `dynamodb.us-west-1.amazonaws.com` | ориентир | 35.71.117.136 | AS16509 AMAZON-02 | TCP 443: 442.1 мс |  |
| ✅ | Мексика | `ping-mx.ds.on.epicgames.com` | игровой | 78.12.236.48 | AS16509 AMAZON-02 | ICMP: 177.5 мс |  |
| ✅ | Бразилия, Сан-Паулу | `ping-sao.ds.on.epicgames.com` | игровой | 15.228.25.156 | AS16509 AMAZON-02 | ICMP: 220.5 мс |  |
| ✅ | Бразилия, Сан-Паулу | `ping-br.ds.on.epicgames.com` | игровой | 15.228.25.118 | AS16509 AMAZON-02 | ICMP: 222.6 мс |  |
| ✅ | Бразилия, Сан-Паулу | `dynamodb.sa-east-1.amazonaws.com` | ориентир | 35.71.106.128 | AS16509 AMAZON-02 | TCP 443: 224.3 мс |  |
| ✅ | Япония, Токио | `ping-tok.ds.on.epicgames.com` | игровой | 35.72.18.106 | AS16509 AMAZON-02 | ICMP: 244.0 мс |  |
| ✅ | Япония, Токио | `ping-asia.ds.on.epicgames.com` | игровой | 35.72.18.156 | AS16509 AMAZON-02 | ICMP: 247.0 мс |  |
| ✅ | Япония, Токио | `dynamodb.ap-northeast-1.amazonaws.com` | ориентир | 35.71.114.101 | AS16509 AMAZON-02 | TCP 443: 246.0 мс |  |
| ✅ | Австралия, Сидней | `ping-syd.ds.on.epicgames.com` | игровой | 3.25.159.65 | AS16509 AMAZON-02 | ICMP: 287.9 мс |  |
| ✅ | Австралия, Сидней | `ping-oce.ds.on.epicgames.com` | игровой | 3.25.159.42 | AS16509 AMAZON-02 | ICMP: 287.8 мс |  |
| ✅ | Австралия, Сидней | `dynamodb.ap-southeast-2.amazonaws.com` | ориентир | 35.71.97.103 | AS16509 AMAZON-02 | TCP 443: 289.2 мс |  |

## League of Legends

| | Регион | Адрес | Тип | IP | Владелец | Замер | Город |
|---|---|---|---|---|---|---|---|
| ✅ | EU West (Амстердам) | `westeurope.api.cognitive.microsoft.com` | ориентир | 20.61.99.32 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 34.1 мс |  |
| ⚠️ | EU West (Амстердам) | `104.160.141.3` | игровой | 104.160.141.3 | AS6507 RIOT-NA1 | ICMP: не ответил |  |
| ✅ | EU Nordic & East (Амстердам) | `westeurope.api.cognitive.microsoft.com` | ориентир | 20.61.99.32 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 34.1 мс |  |
| ⚠️ | EU Nordic & East (Амстердам) | `104.160.142.3` | игровой | 104.160.142.3 | AS6507 RIOT-NA1 | ICMP: не ответил |  |
| ✅ | North America (Чикаго) | `northcentralus.api.cognitive.microsoft.com` | ориентир | 20.125.164.145 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 126.0 мс |  |
| ✅ | Brazil (Сан-Паулу) | `dynamodb.sa-east-1.amazonaws.com` | ориентир | 35.71.106.128 | AS16509 AMAZON-02 | TCP 443: 224.3 мс |  |
| ✅ | Oceania (Сидней) | `dynamodb.ap-southeast-2.amazonaws.com` | ориентир | 35.71.97.103 | AS16509 AMAZON-02 | TCP 443: 289.2 мс |  |

## Valorant

| | Регион | Адрес | Тип | IP | Владелец | Замер | Город |
|---|---|---|---|---|---|---|---|
| ✅ | Франкфурт | `dynamodb.eu-central-1.amazonaws.com` | ориентир | 35.71.105.101 | AS16509 AMAZON-02 | TCP 443: 34.0 мс |  |
| ✅ | Франкфурт | `3.120.0.0` | ориентир | 3.120.0.0 | AS16509 AMAZON-02 | ICMP: 31.8 мс |  |
| ✅ | Париж | `dynamodb.eu-west-3.amazonaws.com` | ориентир | 35.71.101.101 | AS16509 AMAZON-02 | TCP 443: 41.8 мс |  |
| ✅ | Париж | `35.180.0.253` | ориентир | 35.180.0.253 | AS16509 AMAZON-02 | ICMP: 40.1 мс |  |
| ✅ | Лондон | `dynamodb.eu-west-2.amazonaws.com` | ориентир | 35.71.111.129 | AS16509 AMAZON-02 | TCP 443: 42.0 мс |  |
| ✅ | Лондон | `3.8.0.0` | ориентир | 3.8.0.0 | AS16509 AMAZON-02 | ICMP: 38.0 мс |  |
| ✅ | Стокгольм | `dynamodb.eu-north-1.amazonaws.com` | ориентир | 35.71.98.10 | AS16509 AMAZON-02 | TCP 443: 33.7 мс |  |
| ✅ | Варшава | `polandcentral.api.cognitive.microsoft.com` | ориентир | 20.215.6.144 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 18.1 мс |  |
| ✅ | Варшава | `storage.europe-central2.rep.googleapis.com` | ориентир | 34.1.90.88 | AS15169 GOOGLE | TCP 443: 15.3 мс | 1.9 мс из Warsaw, PL |
| ✅ | Мадрид | `spaincentral.api.cognitive.microsoft.com` | ориентир | 68.221.40.8 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 56.0 мс |  |
| ✅ | Мадрид | `storage.europe-southwest1.rep.googleapis.com` | ориентир | 34.1.79.16 | AS15169 GOOGLE | TCP 443: 62.2 мс |  |
| ✅ | Тель-Авив | `dynamodb.il-central-1.amazonaws.com` | ориентир | 35.71.122.0 | AS16509 AMAZON-02 | TCP 443: 86.1 мс |  |
| ✅ | США, Вирджиния | `dynamodb.us-east-1.amazonaws.com` | ориентир | 3.218.181.11 | AS14618 AMAZON-AES | TCP 443: 126.5 мс |  |

## Overwatch 2

| | Регион | Адрес | Тип | IP | Владелец | Замер | Город |
|---|---|---|---|---|---|---|---|
| ✅ | Европа (Нидерланды) — адрес 1 | `185.60.112.157` | игровой | 185.60.112.157 | AS57976 BLIZZARD | ICMP: 36.9 мс | 12.4 мс из Paris, FR |
| ✅ | Европа (Нидерланды) — адрес 2 | `185.60.112.158` | игровой | 185.60.112.158 | AS57976 BLIZZARD | ICMP: 36.8 мс |  |
| ✅ | Европа — вход Battle.net | `eu.actual.battle.net` | вход/лобби | 34.141.149.63 | AS396982 GOOGLE-CLOUD-PLATFORM | TCP 1119: 49.8 мс |  |
| ✅ | США Центр | `24.105.62.129` | игровой | 24.105.62.129 | AS57976 BLIZZARD | ICMP: 136.1 мс |  |

## World of Warcraft

| | Регион | Адрес | Тип | IP | Владелец | Замер | Город |
|---|---|---|---|---|---|---|---|
| ✅ | Европа (Амстердам) | `europe.battle.net` | игровой | 37.244.28.156 | AS57976 BLIZZARD | ICMP: 40.5 мс | 13.3 мс из Paris, FR |
| ✅ | Европа (Амстердам) | `185.60.112.157` | игровой | 185.60.112.157 | AS57976 BLIZZARD | ICMP: 36.9 мс | 12.4 мс из Paris, FR |
| ✅ | Европа — вход Battle.net | `eu.actual.battle.net` | вход/лобби | 34.141.149.63 | AS396982 GOOGLE-CLOUD-PLATFORM | TCP 1119: 49.8 мс |  |
| ✅ | Америка | `137.221.105.2` | игровой | 137.221.105.2 | AS57976 BLIZZARD | ICMP: 176.7 мс |  |

## Apex Legends

| | Регион | Адрес | Тип | IP | Владелец | Замер | Город |
|---|---|---|---|---|---|---|---|
| ✅ | Бельгия (GCE) | `storage.europe-west1.rep.googleapis.com` | ориентир | 34.1.92.101 | AS15169 GOOGLE | TCP 443: 43.6 мс |  |
| ✅ | Франкфурт | `dynamodb.eu-central-1.amazonaws.com` | ориентир | 35.71.105.101 | AS16509 AMAZON-02 | TCP 443: 34.0 мс |  |
| ✅ | Франкфурт | `storage.europe-west3.rep.googleapis.com` | ориентир | 34.1.66.222 | AS15169 GOOGLE | TCP 443: 40.6 мс | 1.8 мс из Frankfurt, DE |
| ✅ | Амстердам | `westeurope.api.cognitive.microsoft.com` | ориентир | 20.61.99.32 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 34.1 мс |  |
| ✅ | Лондон | `dynamodb.eu-west-2.amazonaws.com` | ориентир | 35.71.111.129 | AS16509 AMAZON-02 | TCP 443: 42.0 мс |  |

## Call of Duty

| | Регион | Адрес | Тип | IP | Владелец | Замер | Город |
|---|---|---|---|---|---|---|---|
| ✅ | Лондон | `dynamodb.eu-west-2.amazonaws.com` | ориентир | 35.71.111.129 | AS16509 AMAZON-02 | TCP 443: 42.0 мс |  |
| ✅ | Лондон | `uksouth.api.cognitive.microsoft.com` | ориентир | 20.90.132.200 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 41.8 мс |  |
| ✅ | Франкфурт | `dynamodb.eu-central-1.amazonaws.com` | ориентир | 35.71.105.101 | AS16509 AMAZON-02 | TCP 443: 34.0 мс |  |
| ✅ | Франкфурт | `germanywestcentral.api.cognitive.microsoft.com` | ориентир | 20.79.107.32 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 33.0 мс |  |

## Rocket League

| | Регион | Адрес | Тип | IP | Владелец | Замер | Город |
|---|---|---|---|---|---|---|---|
| ✅ | Европа — Франкфурт | `dynamodb.eu-central-1.amazonaws.com` | ориентир | 35.71.105.101 | AS16509 AMAZON-02 | TCP 443: 34.0 мс |  |
| ✅ | Европа — Амстердам | `westeurope.api.cognitive.microsoft.com` | ориентир | 20.61.99.32 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 34.1 мс |  |
| ✅ | US-East — Вирджиния | `dynamodb.us-east-1.amazonaws.com` | ориентир | 3.218.181.11 | AS14618 AMAZON-AES | TCP 443: 126.5 мс |  |

## PUBG: Battlegrounds

| | Регион | Адрес | Тип | IP | Владелец | Замер | Город |
|---|---|---|---|---|---|---|---|
| ✅ | Европа — Франкфурт | `dynamodb.eu-central-1.amazonaws.com` | ориентир | 35.71.105.101 | AS16509 AMAZON-02 | TCP 443: 34.0 мс |  |
| ✅ | Европа — Лондон | `uksouth.api.cognitive.microsoft.com` | ориентир | 20.90.132.200 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 41.8 мс |  |

## Minecraft (Hypixel)

| | Регион | Адрес | Тип | IP | Владелец | Замер | Город |
|---|---|---|---|---|---|---|---|
| ✅ | Hypixel (Северная Америка) | `mc.hypixel.net` | игровой | 172.65.197.160 | AS13335 CLOUDFLARENET | TCP 25565: 14.6 мс; TCP 25565: 14.6 мс; ICMP: 22.7 мс |  |

## Roblox

| | Регион | Адрес | Тип | IP | Владелец | Замер | Город |
|---|---|---|---|---|---|---|---|
| ✅ | Германия, Франкфурт | `dynamodb.eu-central-1.amazonaws.com` | ориентир | 35.71.105.101 | AS16509 AMAZON-02 | TCP 443: 34.0 мс |  |
| ⚠️ | Германия, Франкфурт | `128.116.44.33` | игровой | 128.116.44.33 | AS22697 ROBLOX-PRODUCTION | ICMP: не ответил |  |
| ✅ | Нидерланды, Амстердам | `westeurope.api.cognitive.microsoft.com` | ориентир | 20.61.99.32 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 34.1 мс |  |
| ⚠️ | Нидерланды, Амстердам | `128.116.21.33` | игровой | 128.116.21.33 | AS22697 ROBLOX-PRODUCTION | ICMP: не ответил |  |
| ✅ | Великобритания, Лондон | `dynamodb.eu-west-2.amazonaws.com` | ориентир | 35.71.111.129 | AS16509 AMAZON-02 | TCP 443: 42.0 мс |  |
| ⚠️ | Великобритания, Лондон | `128.116.33.33` | игровой | 128.116.33.33 | AS22697 ROBLOX-PRODUCTION | ICMP: не ответил |  |
| ✅ | Франция, Париж | `dynamodb.eu-west-3.amazonaws.com` | ориентир | 35.71.101.101 | AS16509 AMAZON-02 | TCP 443: 41.8 мс |  |
| ⚠️ | Франция, Париж | `128.116.13.33` | игровой | 128.116.13.33 | AS22697 ROBLOX-PRODUCTION | ICMP: не ответил |  |
| ✅ | США, Вирджиния | `dynamodb.us-east-1.amazonaws.com` | ориентир | 3.218.181.11 | AS14618 AMAZON-AES | TCP 443: 126.5 мс |  |
| ⚠️ | США, Вирджиния | `128.116.53.33` | игровой | 128.116.53.33 | AS22697 ROBLOX-PRODUCTION | ICMP: не ответил |  |
| ✅ | США, Чикаго | `northcentralus.api.cognitive.microsoft.com` | ориентир | 20.125.164.145 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 126.0 мс |  |
| ⚠️ | США, Чикаго | `128.116.48.33` | игровой | 128.116.48.33 | AS22697 ROBLOX-PRODUCTION | ICMP: не ответил |  |
| ✅ | Япония, Токио | `dynamodb.ap-northeast-1.amazonaws.com` | ориентир | 35.71.114.101 | AS16509 AMAZON-02 | TCP 443: 246.0 мс |  |
| ⚠️ | Япония, Токио | `128.116.55.33` | игровой | 128.116.55.33 | AS22697 ROBLOX-PRODUCTION | ICMP: не ответил |  |
| ✅ | Сингапур | `dynamodb.ap-southeast-1.amazonaws.com` | ориентир | 35.71.118.101 | AS16509 AMAZON-02 | TCP 443: 179.3 мс |  |
| ⚠️ | Сингапур | `128.116.50.33` | игровой | 128.116.50.33 | AS22697 ROBLOX-PRODUCTION | ICMP: не ответил |  |

## Brawl Stars

| | Регион | Адрес | Тип | IP | Владелец | Замер | Город |
|---|---|---|---|---|---|---|---|
| ✅ | США, Орегон (AWS us-west-2) | `game.brawlstarsgame.com` | вход/лобби | 44.227.138.182 | AS16509 AMAZON-02 | TCP 9339: 176.4 мс |  |

## Clash Royale

| | Регион | Адрес | Тип | IP | Владелец | Замер | Город |
|---|---|---|---|---|---|---|---|
| ✅ | США, Орегон (AWS us-west-2) | `game.clashroyaleapp.com` | вход/лобби | 35.91.102.45 | AS16509 AMAZON-02 | TCP 9339: 173.5 мс |  |

## Clash of Clans

| | Регион | Адрес | Тип | IP | Владелец | Замер | Город |
|---|---|---|---|---|---|---|---|
| ✅ | США, Вирджиния (AWS us-east-1) | `gamea.clashofclans.com` | игровой | 13.220.222.158 | AS14618 AMAZON-AES | TCP 9339: 124.3 мс |  |

## AWS

| | Регион | Адрес | Тип | IP | Владелец | Замер | Город |
|---|---|---|---|---|---|---|---|
| ✅ | Германия, Франкфурт | `dynamodb.eu-central-1.amazonaws.com` | облако | 35.71.105.101 | AS16509 AMAZON-02 | TCP 443: 34.0 мс |  |
| ✅ | Германия, Франкфурт | `3.120.0.0` | облако | 3.120.0.0 | AS16509 AMAZON-02 | ICMP: 31.8 мс |  |
| ✅ | Швейцария, Цюрих | `dynamodb.eu-central-2.amazonaws.com` | облако | 35.71.121.128 | AS16509 AMAZON-02 | TCP 443: 37.8 мс |  |
| ✅ | Ирландия, Дублин | `dynamodb.eu-west-1.amazonaws.com` | облако | 35.71.75.108 | AS16509 AMAZON-02 | TCP 443: 49.9 мс |  |
| ✅ | Ирландия, Дублин | `18.202.0.0` | облако | 18.202.0.0 | AS16509 AMAZON-02 | ICMP: 46.8 мс |  |
| ✅ | Великобритания, Лондон | `dynamodb.eu-west-2.amazonaws.com` | облако | 35.71.111.129 | AS16509 AMAZON-02 | TCP 443: 42.0 мс |  |
| ✅ | Великобритания, Лондон | `3.8.0.0` | облако | 3.8.0.0 | AS16509 AMAZON-02 | ICMP: 38.0 мс |  |
| ✅ | Франция, Париж | `dynamodb.eu-west-3.amazonaws.com` | облако | 35.71.101.101 | AS16509 AMAZON-02 | TCP 443: 41.8 мс |  |
| ✅ | Франция, Париж | `35.180.0.253` | облако | 35.180.0.253 | AS16509 AMAZON-02 | ICMP: 40.1 мс |  |
| ✅ | Швеция, Стокгольм | `dynamodb.eu-north-1.amazonaws.com` | облако | 35.71.98.10 | AS16509 AMAZON-02 | TCP 443: 33.7 мс |  |
| ✅ | Италия, Милан | `dynamodb.eu-south-1.amazonaws.com` | облако | 35.71.113.100 | AS16509 AMAZON-02 | TCP 443: 44.7 мс |  |
| ✅ | Испания, Арагон | `dynamodb.eu-south-2.amazonaws.com` | облако | 35.71.120.13 | AS16509 AMAZON-02 | TCP 443: 59.8 мс |  |
| ✅ | Израиль, Тель-Авив | `dynamodb.il-central-1.amazonaws.com` | облако | 35.71.122.0 | AS16509 AMAZON-02 | TCP 443: 86.1 мс |  |
| ⚠️ | Бахрейн | `dynamodb.me-south-1.amazonaws.com` | облако | 35.71.99.101 | AS16509 AMAZON-02 | TCP 443: не ответил |  |
| ✅ | ОАЭ | `dynamodb.me-central-1.amazonaws.com` | облако | 13.248.66.10 | AS16509 AMAZON-02 | TCP 443: 144.9 мс |  |
| ✅ | США, Вирджиния | `dynamodb.us-east-1.amazonaws.com` | облако | 3.218.181.11 | AS14618 AMAZON-AES | TCP 443: 126.5 мс |  |
| ✅ | США, Вирджиния | `18.204.0.0` | облако | 18.204.0.0 | AS14618 AMAZON-AES | ICMP: 123.4 мс |  |
| ✅ | США, Огайо | `dynamodb.us-east-2.amazonaws.com` | облако | 35.71.102.109 | AS16509 AMAZON-02 | TCP 443: 130.1 мс |  |
| ✅ | США, Огайо | `3.16.0.0` | облако | 3.16.0.0 | AS16509 AMAZON-02 | ICMP: 128.6 мс |  |
| ✅ | США, Сев. Калифорния | `dynamodb.us-west-1.amazonaws.com` | облако | 35.71.117.136 | AS16509 AMAZON-02 | TCP 443: 442.1 мс |  |
| ✅ | США, Сев. Калифорния | `13.52.0.0` | облако | 13.52.0.0 | AS16509 AMAZON-02 | ICMP: 186.0 мс |  |
| ✅ | США, Орегон | `dynamodb.us-west-2.amazonaws.com` | облако | 35.71.65.126 | AS16509 AMAZON-02 | TCP 443: 174.6 мс |  |
| ✅ | США, Орегон | `18.236.0.0` | облако | 18.236.0.0 | AS16509 AMAZON-02 | ICMP: 173.2 мс |  |
| ✅ | Канада, Монреаль | `dynamodb.ca-central-1.amazonaws.com` | облако | 35.71.119.103 | AS16509 AMAZON-02 | TCP 443: 122.1 мс |  |
| ✅ | Канада, Монреаль | `35.182.0.251` | облако | 35.182.0.251 | AS16509 AMAZON-02 | ICMP: 128.6 мс |  |
| ✅ | Мексика, Керетаро | `dynamodb.mx-central-1.amazonaws.com` | облако | 35.71.125.128 | AS16509 AMAZON-02 | TCP 443: 177.9 мс |  |
| ✅ | Бразилия, Сан-Паулу | `dynamodb.sa-east-1.amazonaws.com` | облако | 35.71.106.128 | AS16509 AMAZON-02 | TCP 443: 224.3 мс |  |
| ✅ | Бразилия, Сан-Паулу | `18.228.0.0` | облако | 18.228.0.0 | AS16509 AMAZON-02 | ICMP: 224.7 мс |  |
| ✅ | Япония, Токио | `dynamodb.ap-northeast-1.amazonaws.com` | облако | 35.71.114.101 | AS16509 AMAZON-02 | TCP 443: 246.0 мс |  |
| ✅ | Япония, Токио | `13.112.63.251` | облако | 13.112.63.251 | AS16509 AMAZON-02 | ICMP: 244.4 мс |  |
| ✅ | Южная Корея, Сеул | `dynamodb.ap-northeast-2.amazonaws.com` | облако | 35.71.109.100 | AS16509 AMAZON-02 | TCP 443: 255.2 мс |  |
| ✅ | Южная Корея, Сеул | `13.124.63.251` | облако | 13.124.63.251 | AS16509 AMAZON-02 | ICMP: 249.6 мс |  |
| ✅ | Сингапур | `dynamodb.ap-southeast-1.amazonaws.com` | облако | 35.71.118.101 | AS16509 AMAZON-02 | TCP 443: 179.3 мс |  |
| ✅ | Сингапур | `13.228.0.251` | облако | 13.228.0.251 | AS16509 AMAZON-02 | ICMP: 175.9 мс |  |
| ✅ | Индия, Мумбаи | `dynamodb.ap-south-1.amazonaws.com` | облако | 35.71.100.110 | AS16509 AMAZON-02 | TCP 443: 190.1 мс |  |
| ✅ | Индия, Мумбаи | `13.126.0.252` | облако | 13.126.0.252 | AS16509 AMAZON-02 | ICMP: 189.2 мс |  |
| ✅ | Гонконг | `dynamodb.ap-east-1.amazonaws.com` | облако | 35.71.107.1 | AS16509 AMAZON-02 | TCP 443: 216.9 мс |  |
| ✅ | Австралия, Сидней | `dynamodb.ap-southeast-2.amazonaws.com` | облако | 35.71.97.103 | AS16509 AMAZON-02 | TCP 443: 289.2 мс |  |
| ✅ | Австралия, Сидней | `13.54.63.252` | облако | 13.54.63.252 | AS16509 AMAZON-02 | ICMP: 293.8 мс |  |
| ✅ | ЮАР, Кейптаун | `dynamodb.af-south-1.amazonaws.com` | облако | 35.71.103.128 | AS16509 AMAZON-02 | TCP 443: 189.2 мс |  |

## Google Cloud

| | Регион | Адрес | Тип | IP | Владелец | Замер | Город |
|---|---|---|---|---|---|---|---|
| ✅ | Польша, Варшава | `storage.europe-central2.rep.googleapis.com` | облако | 34.1.90.88 | AS15169 GOOGLE | TCP 443: 15.3 мс | 1.9 мс из Warsaw, PL |
| ✅ | Германия, Франкфурт | `storage.europe-west3.rep.googleapis.com` | облако | 34.1.66.222 | AS15169 GOOGLE | TCP 443: 40.6 мс | 1.8 мс из Frankfurt, DE |
| ✅ | Германия, Берлин | `storage.europe-west10.rep.googleapis.com` | облако | 34.1.102.44 | AS15169 GOOGLE | TCP 443: 41.8 мс |  |
| ✅ | Нидерланды, Эмсхавен | `storage.europe-west4.rep.googleapis.com` | облако | 34.1.93.99 | AS15169 GOOGLE | TCP 443: 42.4 мс |  |
| ✅ | Бельгия | `storage.europe-west1.rep.googleapis.com` | облако | 34.1.92.101 | AS15169 GOOGLE | TCP 443: 43.6 мс |  |
| ✅ | Великобритания, Лондон | `storage.europe-west2.rep.googleapis.com` | облако | 34.1.78.61 | AS15169 GOOGLE | TCP 443: 43.6 мс |  |
| ✅ | Франция, Париж | `storage.europe-west9.rep.googleapis.com` | облако | 34.1.65.72 | AS15169 GOOGLE | TCP 443: 48.4 мс |  |
| ✅ | Швейцария, Цюрих | `storage.europe-west6.rep.googleapis.com` | облако | 34.1.94.41 | AS15169 GOOGLE | TCP 443: 41.3 мс |  |
| ✅ | Италия, Милан | `storage.europe-west8.rep.googleapis.com` | облако | 34.1.76.0 | AS15169 GOOGLE | TCP 443: 41.2 мс |  |
| ✅ | Испания, Мадрид | `storage.europe-southwest1.rep.googleapis.com` | облако | 34.1.79.16 | AS15169 GOOGLE | TCP 443: 62.2 мс |  |
| ✅ | Финляндия, Хамина | `storage.europe-north1.rep.googleapis.com` | облако | 34.1.91.165 | AS15169 GOOGLE | TCP 443: 37.9 мс |  |
| ✅ | Израиль, Тель-Авив | `storage.me-west1.rep.googleapis.com` | облако | 34.1.82.211 | AS19527 GOOGLE-2 | TCP 443: 87.3 мс |  |
| ✅ | США, Айова | `storage.us-central1.rep.googleapis.com` | облако | 34.1.71.152 | AS15169 GOOGLE | TCP 443: 141.4 мс |  |
| ✅ | США, Сев. Вирджиния | `storage.us-east4.rep.googleapis.com` | облако | 34.1.73.193 | AS15169 GOOGLE | TCP 443: 118.5 мс |  |
| ✅ | Бразилия, Сан-Паулу | `storage.southamerica-east1.rep.googleapis.com` | облако | 34.1.97.34 | AS15169 GOOGLE | TCP 443: 242.4 мс |  |
| ✅ | Япония, Токио | `storage.asia-northeast1.rep.googleapis.com` | облако | 34.1.85.188 | AS15169 GOOGLE | TCP 443: 232.6 мс |  |
| ✅ | Австралия, Сидней | `storage.australia-southeast1.rep.googleapis.com` | облако | 34.1.89.31 | AS15169 GOOGLE | TCP 443: 295.5 мс |  |

## Microsoft Azure

| | Регион | Адрес | Тип | IP | Владелец | Замер | Город |
|---|---|---|---|---|---|---|---|
| ✅ | Польша, Варшава | `polandcentral.api.cognitive.microsoft.com` | облако | 20.215.6.144 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 18.1 мс |  |
| ✅ | Германия, Франкфурт | `germanywestcentral.api.cognitive.microsoft.com` | облако | 20.79.107.32 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 33.0 мс |  |
| ✅ | Австрия, Вена | `austriaeast.handler.control.monitor.azure.com` | облако | 68.210.30.192 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 27.5 мс |  |
| ✅ | Нидерланды, Амстердам | `westeurope.api.cognitive.microsoft.com` | облако | 20.61.99.32 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 34.1 мс |  |
| ✅ | Ирландия, Дублин | `northeurope.api.cognitive.microsoft.com` | облако | 52.146.133.3 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 46.2 мс |  |
| ✅ | Франция, Париж | `francecentral.api.cognitive.microsoft.com` | облако | 20.111.5.9 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 40.7 мс |  |
| ✅ | Великобритания, Лондон | `uksouth.api.cognitive.microsoft.com` | облако | 20.90.132.200 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 41.8 мс |  |
| ✅ | Швеция, Евле | `swedencentral.api.cognitive.microsoft.com` | облако | 51.12.73.214 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 35.2 мс |  |
| ✅ | Италия, Милан | `italynorth.api.cognitive.microsoft.com` | облако | 4.232.98.184 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 39.5 мс |  |
| ✅ | Испания, Мадрид | `spaincentral.api.cognitive.microsoft.com` | облако | 68.221.40.8 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 56.0 мс |  |
| ✅ | Швейцария, Цюрих | `switzerlandnorth.api.cognitive.microsoft.com` | облако | 20.208.144.210 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 40.2 мс |  |
| ✅ | Норвегия, Осло | `norwayeast.api.cognitive.microsoft.com` | облако | 51.120.233.161 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 39.5 мс |  |
| ✅ | Израиль | `israelcentral.handler.control.monitor.azure.com` | облако | 51.58.31.112 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 72.3 мс |  |
| ✅ | ОАЭ, Дубай | `uaenorth.api.cognitive.microsoft.com` | облако | 20.74.197.139 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 131.1 мс |  |
| ✅ | Катар, Доха | `qatarcentral.api.cognitive.microsoft.com` | облако | 20.21.37.104 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 123.5 мс |  |
| ✅ | США, Вирджиния | `eastus.api.cognitive.microsoft.com` | облако | 20.232.91.180 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 112.4 мс |  |
| ✅ | США, Чикаго | `northcentralus.api.cognitive.microsoft.com` | облако | 20.125.164.145 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 126.0 мс |  |
| ✅ | Бразилия, Сан-Паулу | `brazilsouth.api.cognitive.microsoft.com` | облако | 191.234.138.150 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 214.9 мс |  |
| ✅ | Япония, Токио | `japaneast.api.cognitive.microsoft.com` | облако | 20.191.161.227 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 267.9 мс |  |
| ✅ | Сингапур | `southeastasia.api.cognitive.microsoft.com` | облако | 23.98.109.37 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 200.1 мс |  |
| ✅ | Австралия, Сидней | `australiaeast.api.cognitive.microsoft.com` | облако | 20.53.44.203 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 300.6 мс |  |
| ✅ | ЮАР, Йоханнесбург | `southafricanorth.api.cognitive.microsoft.com` | облако | 102.133.221.129 | AS8075 MICROSOFT-CORP-MSN-AS-BLOCK | TCP 443: 202.1 мс |  |

## Valve SDR (CS2 / Dota 2)

Список ретрансляторов приложение берёт из официального конфига Valve при каждом запуске (кеш на сутки, при отсутствии сети — встроенная копия). Здесь проверен первый ретранслятор каждого POP.

| | POP | Описание Valve | Ретранслятор | Владелец | ICMP |
|---|---|---|---|---|---|
| ✅ | ams | Amsterdam (Netherlands) | 155.133.248.36 | AS32590 VALVE-CORPORATION | 35.6 мс |
| ✅ | atl | Atlanta (Georgia) | 162.254.199.170 | AS32590 VALVE-CORPORATION | 123.6 мс |
| ✅ | bom2 | Mumbai (India) | 155.133.224.20 | AS32590 VALVE-CORPORATION | 167.4 мс |
| ✅ | ctum | Alibaba Cloud Chengdu - Mobile (China) | 112.45.45.129 | AS139080 CMNET-SCIDC-CN | 346.4 мс |
| ✅ | ctut | Alibaba Cloud Chengdu - Telecom (China) | 118.123.224.192 | AS38283 CHINANET-SCIDC-AS-AP | 275.9 мс |
| ⚠️ | ctuu | Alibaba Cloud Chengdu - Unicom (China) | 101.206.160.192 | AS4837 CHINA169-Backbone | не ответил |
| ✅ | dfjr | Datapacket Fujairah (UAE) | 89.222.117.194 | AS60068 CDN77 | 146.1 мс |
| ✅ | dfra | Datapacket Frankfurt (Germany) | 89.222.108.161 | AS60068 CDN77 | 35.7 мс |
| ✅ | dfw | Dallas (Texas) | 162.254.194.37 | AS32590 VALVE-CORPORATION | 138.8 мс |
| ✅ | dlhr | Datapacket London (England) | 212.102.63.139 | AS60068 CDN77 | 44.3 мс |
| ✅ | dvie | Datapacket Vienna (Austria) | 152.233.52.97 | AS60068 CDN77 | 42.4 мс |
| ✅ | dxb | Dubai (United Arab Emirates) | 185.25.183.163 | AS32590 VALVE-CORPORATION | 140.6 мс |
| ✅ | eze | Buenos Aires (Argentina) | 155.133.255.98 | AS32590 VALVE-CORPORATION | 277.7 мс |
| ✅ | fra | Frankfurt (Germany) | 155.133.226.68 | AS32590 VALVE-CORPORATION | 32.5 мс |
| ✅ | gru | Sao Paulo (Brazil) | 155.133.227.35 | AS32590 VALVE-CORPORATION | 245.0 мс |
| ✅ | gum | Guam | 185.25.180.18 | AS32590 VALVE-CORPORATION | 268.4 мс |
| ✅ | hkg | Hong Kong | 103.28.54.163 | AS32590 VALVE-CORPORATION | 236.7 мс |
| ✅ | iad | Sterling (Virginia) | 162.254.192.88 | AS32590 VALVE-CORPORATION | 126.2 мс |
| ✅ | jnb | Johannesburg (South Africa) | 155.133.238.178 | AS32590 VALVE-CORPORATION | 198.4 мс |
| ✅ | lax | Los Angeles (California) | 162.254.195.52 | AS32590 VALVE-CORPORATION | 173.3 мс |
| ✅ | lhr | London (England) | 162.254.196.66 | AS32590 VALVE-CORPORATION | 38.0 мс |
| ✅ | lim | Lima (Peru) | 155.133.244.35 | AS32590 VALVE-CORPORATION | 218.0 мс |
| ✅ | maa2 | Chennai - Ambattur (India) | 155.133.225.18 | AS32590 VALVE-CORPORATION | 213.9 мс |
| ✅ | mad | Madrid (Spain) | 155.133.246.34 | AS32590 VALVE-CORPORATION | 55.8 мс |
| ✅ | ord | Chicago (Illinois) | 162.254.193.71 | AS32590 VALVE-CORPORATION | 121.7 мс |
| ✅ | par | Paris (France) | 185.25.182.18 | AS32590 VALVE-CORPORATION | 38.8 мс |
| ✅ | pekm | Alibaba Cloud Beijing - Mobile (China) | 39.156.182.1 | AS9808 CHINAMOBILE-CN | 266.1 мс |
| ✅ | pekt | Alibaba Cloud Beijing - Telecom (China) | 114.113.213.1 | AS23724 CHINANET-IDC-BJ-AP | 238.3 мс |
| ✅ | peku | Alibaba Cloud Beijing - Unicom (China) | 111.206.90.1 | AS4808 CHINA169-BJ | 265.9 мс |
| ✅ | pvgm | Alibaba Cloud Shanghai - Mobile (China) | 117.185.19.1 | AS24400 CMNET-V4shanghai-AS-AP | 315.3 мс |
| ✅ | pvgt | Alibaba Cloud Shanghai - Telecom (China) | 61.152.104.1 | AS4811 CHINANET-SHANGHAI-MAN | 271.4 мс |
| ✅ | pvgu | Alibaba Cloud Shanghai - Unicom (China) | 140.206.227.129 | AS17621 CNCGROUP-SH | 234.8 мс |
| ✅ | scl | Santiago (Chile) | 155.133.249.163 | AS32590 VALVE-CORPORATION | 261.3 мс |
| ✅ | sea | Seattle (Washington) | 205.196.6.135 | AS32590 VALVE-CORPORATION | 166.4 мс |
| ✅ | seo | Seoul (South Korea) | 146.66.152.36 | AS32590 VALVE-CORPORATION | 239.5 мс |
| ✅ | sgp | Singapore | 103.10.124.116 | AS32590 VALVE-CORPORATION | 172.6 мс |
| ✅ | sto | Stockholm - Kista (Sweden) | 162.254.198.41 | AS32590 VALVE-CORPORATION | 36.5 мс |
| ✅ | sto2 | Stockholm - Bromma (Sweden) | 155.133.252.37 | AS32590 VALVE-CORPORATION | 31.8 мс |
| ✅ | syd | Sydney (Australia) | 103.10.125.20 | AS32590 VALVE-CORPORATION | 271.6 мс |
| ✅ | tgdm | Tencent Guangzhou - Mobile (China) | 120.233.106.112 | AS9808 CHINAMOBILE-CN | 277.9 мс |
| ✅ | tgdt | Tencent Guangzhou - Telecom (China) | 183.60.122.2 | AS4134 CHINANET-BACKBONE | 246.8 мс |
| ✅ | tgdu | Tencent Guangzhou - Unicom (China) | 58.254.163.32 | AS136958 UNICOM-GuangZhou-IDC | 313.0 мс |
| ✅ | tyo | Tokyo Koto City (Japan) | 45.121.184.5 | AS32590 VALVE-CORPORATION | 242.7 мс |
| ✅ | vie | Vienna (Austria) | 146.66.155.66 | AS32590 VALVE-CORPORATION | 44.9 мс |
| ✅ | waw | Warsaw (Poland) | 155.133.230.100 | AS32590 VALVE-CORPORATION | 14.8 мс |

