# Most GRYFEXPERT przez Home Assistant

## Wersja 0.3.27 · aktualizacje CHAIN2

Panel HA oraz most GRYFEXPERT 0.5.135 obsługują CHAIN1 i CHAIN2 dla R0806T, R0808, S0804, R0806T-OLD, S0804-OLD, S0804-OLD-1284, R0808-STM i LED0812-STM. Dla S0804-OLD-1284 używaj jego własnej aplikacji i wspólnego bootloadera S0804. Bramka ETH0606T wymaga FW 44 lub nowszego dla szybkiego przekazywania. ETH-Mini-0404T zachowuje identyfikatory encji starszej instalacji. Własne aktualizacje bramek wykonuje Programator.

Zainstaluj nowe oprogramowanie klienta i mostu przed wymianą bootloadera. Przy zgodnym starszym bootloaderze pozostaje CHAIN1. Wybór następuje przed rozpoczęciem zapisu. Utrata potwierdzenia fragmentu powoduje ponowienie całego bloku. Po przerwaniu dokończ zapis tego samego modułu. Zwolnienie blokady wymaga potwierdzenia CRC, startu aplikacji i jej tożsamości.

## Konfiguracja modułów przez Home Assistant

Integracja GRYFSMART 0.3.18 udostępnia natywny panel **GRYFEXPERT** w pasku bocznym Home Assistant, pod adresem `/gryfexpert`. Konfiguracja nazw i reguł, import nazw/grup projektu, diagnostyka połączenia i aktualizacja Flash działają w przeglądarce bez uruchamiania programu Windows. Pełny konfigurator Windows 0.5.94 może dodatkowo korzystać z mostu HA. Dotychczasowy adres `/gryfsmart-config` pozostaje zgodnym aliasem.

### Instalacja integracji

**HA 2026.11 i nowszy:** otwórz **Ustawienia → Marketplace → Dodaj z linku**, podaj `https://github.com/GRYF-SMART/ha-gryfsmart`, otwórz **GRYFSMART**, wybierz **0.3.18 lub nowszą → Zainstaluj** i uruchom HA ponownie. Wbudowany Marketplace zastępuje HACS; dodanie własnego repozytorium może wymagać połączenia GitHub. [Dokumentacja Marketplace](https://www.home-assistant.io/integrations/marketplace/).

**HA 2025.6–2026.10:** użyj HACS, dodaj powyższe repozytorium jako **Integration**, pobierz GRYFSMART i uruchom HA ponownie.

Istniejąca sekcja `gryfsmart:` w YAML jest importowana automatycznie. Zachowaj ją i nie twórz drugiego połączenia z tym samym portem. Nową integrację dodaj w **Ustawienia → Urządzenia i usługi** tylko wtedy, gdy nie masz istniejącego YAML ani wpisu GRYFSMART.

### Aktualizacja bezpośrednio w HA

1. Zaktualizuj integrację do 0.3.18 lub nowszej i uruchom HA ponownie. Zaloguj się jako administrator i otwórz **GRYFEXPERT → Aktualizacja Flash modułów**.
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

Flash przez most HA obsługuje **R0806T, R0808 i S0804** z bootloaderem **v11-chain1 lub v13-chain1-jtag-off**, S0804 także **v12-chain1-led-on**, **S0804-OLD** z **v1-s0804-old** oraz **R0806T-OLD** z **v12–v15-old644p**. Pierwsza instalacja bootloadera AVR wymaga ISP/USBasp. Obsługiwane są adapter przy HA i trasowanie do tych modułów przez ETH0606T lub ETH-Mini-GATE. Firmware samych bramek ETH oraz R0808-STM aktualizuj dotychczasową obsługiwaną metodą. Zwykły terminal nie udostępnia operacji Flash. Komendy CHAIN zapisu są dopuszczane wyłącznie w uzgodnionej sesji i dla przypisanego celu.

Most TCP przesyła klucz i komendy bez szyfrowania. Korzystaj z zaufanej sieci lokalnej lub VPN, bez przekierowania portu do Internetu. Zmiana klucza lub wyłączenie mostu w opcjach przeładowuje integrację i kończy dotychczasową sesję.

### Migracja starszej konfiguracji YAML

Przed zastąpieniem starego sterownika wykonaj pełną kopię zapasową HA. Wersja 0.3.18 importuje istniejącą sekcję `gryfsmart:` z polami `port`, `module_count`, `light`, `output`, `cover`, `input` i `binary_sensor`, także z plików `!include`. Zachowaj dokładne nazwy i ID kanałów. Import używa tych samych identyfikatorów rejestru co poprzedni sterownik: `light.*` pozostają światłami, `output` przełącznikami, `cover` roletami, a `input` czujnikami `sensor.*` o wartościach 0/1/2/3 (kontakt/krótkie/długie naciśnięcie). Zachowane są nazwy użytkownika i przypisania pomieszczeń. Import nie edytuje pulpitów ani automatyzacji i nie zapisuje ustawień do modułów. Stare pole `cover.time` jest zachowane w mapowaniu, ale nie jest wysyłane do firmware. Oba sterowniki nie mogą równocześnie korzystać z jednego portu.

Zgodność konfiguracji YAML nie oznacza obsługi starego firmware modułów. Nowy protokół wymaga tekstowej identyfikacji modelu, obsługiwanej wersji aplikacji i poprawnej trasy. Gdy moduły nie odpowiadają lub wersja jest za stara, konfiguracja nie zostanie uznana za gotową. Nie należy omijać tej kontroli przez przypisanie modelu na podstawie samego adresu. W takim przypadku zachowaj starą instalację i wykonaj osobno autoryzowaną aktualizację modułów. Pierwsze wgranie bootloadera nadal wymaga ISP.

W panelu **GRYFEXPERT → Połączenie** przycisk **Sprawdź połączenie (odczyt)** odczytuje bieżące stany i pokazuje odpowiedzi poszczególnych modułów. Nie przełącza wyjść i nie zapisuje konfiguracji. Test odmawia działania w trakcie sesji serwisowej lub odzyskiwania Flash. Testy wydania wykonano na symulatorach komunikacji i rzeczywistym środowisku HA w CI. Odbiór fizycznego adaptera i modułów wymaga testu instalacyjnego.

