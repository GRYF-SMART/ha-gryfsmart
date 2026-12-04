# Most GRYFEXPERT przez Home Assistant

## Konfiguracja modułów przez Home Assistant

Integracja GRYFSMART 0.3.17 obsługuje aktualizacje w panelu HA. Połączenie z konfiguratora wymaga GRYFEXPERT 0.5.94 lub nowszego.

### Aktualizacja bezpośrednio w HA

1. Zaktualizuj integrację do 0.3.17 lub nowszej i uruchom HA ponownie. Zaloguj się jako administrator i otwórz **GRYFSMART — Konfiguracja → Aktualizacja Flash modułów**.
2. Wybierz moduł i kliknij **Sprawdź i pobierz firmware**. HA pobierze manifest i właściwy HEX z publicznego wydania GitHub oraz sprawdzi MCU, zegar, SHA-256, rekordy HEX i granicę bootloadera. Wymagany jest dostęp HTTPS do GitHub.
3. Sprawdź model, ID oraz bieżącą i docelową wersję. Kliknij **Aktualizuj Flash** i potwierdź wyłączenie wyjść. Zapewnij ciągłe zasilanie i połączenie.
4. Panel pokaże postęp. Zadanie działa w tle także po opuszczeniu panelu. Zakończenie wymaga CRC całego obrazu, startu aplikacji i ponownego odczytu wersji. Po zakończeniu HA wznowi odczyty stanów.
5. Po przerwaniu lub restarcie HA wybierz ten sam moduł i ponów **Sprawdź i pobierz firmware → Aktualizuj Flash**. Blokada sterowania pozostaje zapisana do pomyślnego zakończenia. Komunikat w panelu wskazuje moduł wymagający odzyskania.

Panel działa samodzielnie w Home Assistant i korzysta z jego istniejącego połączenia RS-232 lub ETH. Sterowanie z GRYFEXPERT i lokalny zapis w HA dzielą tę samą wyłączność i trwałą blokadę. Aktualizacja z panelu HA korzysta z uwierzytelnienia administratora HA. Opcja mostu TCP dla GRYFEXPERT może pozostać wyłączona.

### Połączenie z GRYFEXPERT

1. Udostępnij adapter USB/RS-232 systemowi Home Assistant. W integracji GRYFSMART wybierz RS-232 i stałą ścieżkę `/dev/serial/by-id/...`. Parametry portu to 115200 bit/s, 8N1, bez kontroli przepływu. Most może też używać istniejącego połączenia integracji z ETH0606T lub ETH-Mini-GATE.
2. Otwórz **Ustawienia → Urządzenia i usługi → GRYFSMART → Konfiguruj → GRYFEXPERT — most serwisowy**. Włącz most, wybierz wolny port TCP, domyślnie **4212**, identyfikator, domyślnie **HA-1**, i klucz parowania złożony z 32 znaków hex. Zachowaj wygenerowany losowy klucz. Każda instancja integracji wymaga własnego portu.
3. W GRYFEXPERT wybierz **Home Assistant**. Podaj adres komputera HA, np. `homeassistant.local`, port mostu, identyczny identyfikator oraz klucz. Port 4212 jest oddzielny od portu panelu HA 8123. Jeżeli HA działa w kontenerze, udostępnij również port mostu w konfiguracji sieci kontenera.
4. Wybierz **Połącz**, następnie rozpoznaj moduły i odczytaj konfigurację. Dostępne są konfiguracja reguł, nazwy i zapis konfiguracji. Aby wgrać firmware, wybierz moduł, otwórz **Informacje → Oprogramowanie modułu**, pobierz zweryfikowany HEX z GitHub lub wskaż lokalny plik i wybierz **Aktualizuj soft**. Potwierdź wybrany model i pozycję. Zapis wyłącza wyjścia modułu i wymaga ciągłego zasilania.
5. Zapisz projekt i wybierz **Rozłącz**. HA ponownie otworzy połączenie, sprawdzi tożsamość modułu i odczyta nazwy oraz stany. Po zmianie adresów lub składu sieci wykonaj ponowne wykrywanie w HA.

Podczas sesji tylko GRYFEXPERT korzysta z komunikacji. HA wstrzymuje odpytywanie, a próba sterowania z HA zwraca błąd sesji serwisowej. Takie komendy nie są odkładane do późniejszego wykonania. Encje modułów są tymczasowo niedostępne. Czujnik diagnostyczny **GRYFEXPERT — sesja serwisowa** pokazuje `disabled`, `ready`, `active`, `flashing` lub `recovery_required`. Drugi klient otrzymuje odmowę. Utrata połączenia lub brak heartbeat przez 8 sekund kończy sesję. Po konfiguracji HA przywraca odczyty. Jeżeli rozpoczęto Flash, trwała blokada pozostaje aktywna również po restarcie HA. Połącz ponownie GRYFEXPERT, wybierz ten sam moduł i ponów wgrywanie od początku. Zakończenie wymaga potwierdzenia CRC całego obrazu, startu aplikacji i jej tożsamości. Samo rozłączenie lub restart nie usuwa blokady. Nie zmieniaj kolejności modułów ani ich adresów w trakcie odzyskiwania. Wyładowanie integracji i zatrzymanie HA zamykają sesję oraz serwer mostu.

Flash przez most HA obsługuje **R0806T, R0808 i S0804** z bootloaderem **v11-chain1 lub v13-chain1-jtag-off**, S0804 także **v12-chain1-led-on**, **S0804-OLD** z **v1-s0804-old** oraz **R0806T-OLD** z **v12–v15-old644p**. Pierwsza instalacja bootloadera AVR wymaga ISP/USBasp. Obsługiwane są adapter przy HA i trasowanie do tych modułów przez ETH0606T lub ETH-Mini-GATE. Firmware samych bramek ETH oraz R0808 STM aktualizuj dotychczasową obsługiwaną metodą. Zwykły terminal nie udostępnia operacji Flash. Komendy CHAIN zapisu są dopuszczane wyłącznie w uzgodnionej sesji i dla przypisanego celu.

Most TCP przesyła klucz i komendy bez szyfrowania. Korzystaj z zaufanej sieci lokalnej lub VPN, bez przekierowania portu do Internetu. Zmiana klucza lub wyłączenie mostu w opcjach przeładowuje integrację i kończy dotychczasową sesję.

Aktualizacja istniejącej integracji zachowuje jej identyfikatory encji. Przy zastępowaniu starszego, odrębnego sterownika wykonaj kopię zapasową HA i zaplanuj mapowanie encji, zwłaszcza istniejących `light.*` na wyjścia `switch.*`. Instalacja mostu sama nie migruje pulpitu ani automatyzacji. Testy wykonano na symulatorach komunikacji. Odbiór fizycznego adaptera i modułów wymaga testu instalacyjnego.

