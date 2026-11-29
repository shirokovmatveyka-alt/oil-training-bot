# Russian Trusted Root CA для клиента MAX

Источник: https://gu-st.ru/content/lending/russian_trusted_root_ca_pem.crt
Официальная страница: https://www.gosuslugi.ru/crt
Требование MAX: https://dev.max.ru/docs-api

Загружен 29 ноября 2026 по HTTPS с проверкой сертификата источника.
SHA-256 отпечаток сертификата (DER):
`D2:6D:2D:02:31:B7:C3:9F:92:CC:73:85:12:BA:54:10:35:19:E4:40:5D:68:B5:BD:70:3E:97:88:CA:8E:CF:31`.

Subject и Issuer: C=RU, O=The Ministry of Digital Development and Communications,
CN=Russian Trusted Root CA. Срок действия: 01.03.2022 — 27.02.2032.
Самоподпись проверена `openssl verify -CAfile <сертификат> <сертификат>`.

Клиент MAX добавляет корень к системным доверенным сертификатам в своём SSLContext.
Проверка имени сервера и сертификатной цепочки остаётся включённой.
Системное хранилище, Telegram и другие процессы не изменяются.
Операторский CA_FILE при необходимости добавляется отдельно.

Сертификат включён в репозиторий и образ; загрузка сертификатов при старте бота не требуется.
