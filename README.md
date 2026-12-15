# GRYFSMART dla Home Assistant

**[Pobierz najnowszą integrację 0.3.19 ZIP](https://github.com/GRYF-SMART/ha-gryfsmart/releases/download/v0.3.19/GRYFSMART-HomeAssistant-0.3.19.zip)**

| Wersja | Data publikacji | Pobieranie | Zmiany |
|---|---|---|---|
| **0.3.19** | 2026-12-15 | [Pobierz](https://github.com/GRYF-SMART/ha-gryfsmart/releases/download/v0.3.19/GRYFSMART-HomeAssistant-0.3.19.zip) | GRYFSMART Home Assistant 0.3.19 — projekty chmury GRYFSMART w panelu HA. Logowanie loginem lub adresem e-mail i hasłem do tego samego konta chmury co GRYFEXPERT. Sesja jest przypisana do administratora HA, przechowywana w pamięci backendu i ważna do 15 minut. Hasło jest używane tylko przy logowaniu; Google OAuth nie jest obsługiwane w HA. Lista projektów i… [Pełny opis](https://github.com/GRYF-SMART/ha-gryfsmart/releases/tag/v0.3.19) |
| **0.3.18** | 2026-12-04 | [Pobierz](https://github.com/GRYF-SMART/ha-gryfsmart/releases/download/v0.3.18/GRYFSMART-HomeAssistant-0.3.18.zip) | GRYFSMART Home Assistant 0.3.18 — GRYFEXPERT w panelu HA i migracja starej konfiguracji YAML. Panel administracyjny GRYFEXPERT działa w Home Assistant i korzysta z istniejącego połączenia integracji. Udostępnia obsługiwane przez panel ustawienia modułów i aktualizacje Flash bez uruchamiania programu Windows. Import starszej konfiguracji YAML zachowuje… [Pełny opis](https://github.com/GRYF-SMART/ha-gryfsmart/releases/tag/v0.3.18) |
| **0.3.17** | 2026-12-04 | [Pobierz](https://github.com/GRYF-SMART/ha-gryfsmart/releases/download/v0.3.17/GRYFSMART-HomeAssistant-0.3.17.zip) | GRYFEXPERT 0.5.94 i Home Assistant 0.3.17 — Flash bezpośrednio w panelu HA oraz konfiguracja i Flash przez most GRYFEXPERT. Panel HA GRYFSMART — Konfiguracja: wybór modułu, pobranie publicznego HEX z kontrolą SHA-256/modelu/MCU/zegara, potwierdzenie administratora, zapis w tle i postęp. Aktualizacja działa także przy wyłączonym zewnętrznym moście TCP. Wybór… [Pełny opis](https://github.com/GRYF-SMART/ha-gryfsmart/releases/tag/v0.3.17) |

## Konfiguracja modułów przez Home Assistant

Integracja GRYFSMART 0.3.19 udostępnia natywny panel **GRYFEXPERT** w pasku bocznym Home Assistant, pod adresem `/gryfexpert`, oraz projekty chmury GRYFSMART. Konfiguracja nazw i reguł, import nazw/grup projektu, diagnostyka połączenia i aktualizacja Flash działają w przeglądarce bez uruchamiania programu Windows. Pełny konfigurator Windows 0.5.94 może dodatkowo korzystać z mostu HA. Dotychczasowy adres `/gryfsmart-config` pozostaje zgodnym aliasem.

### Projekty chmury GRYFSMART — od 0.3.19

W **GRYFEXPERT → Nazwy z projektu i nazwy regulatorów → Projekt z chmury GRYFSMART** zaloguj się loginem lub e-mailem i hasłem do tego samego konta co w programie GRYFEXPERT. Pobierz listę projektów, wybierz projekt i bieżącą lub historyczną wersję, a następnie **Pobierz podgląd**. Po sprawdzeniu ID i modeli modułów oraz nazw i pomieszczeń wybierz **Importuj nazwy i pomieszczenia do HA**. Import zapisuje etykiety i grupy lokalnie w HA. Etykiety projektu mogą mieć do 100 znaków; nazwy w EEPROM urządzenia nadal mają limit 18 znaków.

Edytor reguł projektu umożliwia zmianę reguł i dodanie ich w wolnych pozycjach. Jawny zapis do chmury tworzy nową wersję projektu dostępną także dla GRYFEXPERT. Sprawdzana rewizja blokuje nadpisanie zmian innej sesji; przy niepewnym wyniku ponów ten sam przygotowany zapis. Zapis wersji w chmurze jest osobny od zapisu konfiguracji do fizycznego modułu.

Sesja chmury jest przypisana do administratora HA, trwa do 15 minut i pozostaje wyłącznie w pamięci backendu; hasło jest używane tylko do logowania. Panel nie obsługuje Google OAuth: użyj konta z loginem lub e-mailem i hasłem tej samej chmury. API korzysta z HTTPS pod stałym adresem `retusz.home.pl`. [Pełna instrukcja i postępowanie przy konflikcie wersji](https://github.com/GRYF-SMART/ha-gryfsmart/blob/main/CLOUD.md).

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

Flash przez most HA obsługuje **R0806T, R0808 i S0804** z bootloaderem **v11-chain1 lub v13-chain1-jtag-off**, S0804 także **v12-chain1-led-on**, **S0804-OLD** z **v1-s0804-old** oraz **R0806T-OLD** z **v12–v15-old644p**. Pierwsza instalacja bootloadera AVR wymaga ISP/USBasp. Obsługiwane są adapter przy HA i trasowanie do tych modułów przez ETH0606T lub ETH-Mini-GATE. Firmware samych bramek ETH oraz R0808 STM aktualizuj dotychczasową obsługiwaną metodą. Zwykły terminal nie udostępnia operacji Flash. Komendy CHAIN zapisu są dopuszczane wyłącznie w uzgodnionej sesji i dla przypisanego celu.

Most TCP przesyła klucz i komendy bez szyfrowania. Korzystaj z zaufanej sieci lokalnej lub VPN, bez przekierowania portu do Internetu. Zmiana klucza lub wyłączenie mostu w opcjach przeładowuje integrację i kończy dotychczasową sesję.

### Migracja starszej konfiguracji YAML

Przed zastąpieniem starego sterownika wykonaj pełną kopię zapasową HA. Wersja 0.3.18 importuje istniejącą sekcję `gryfsmart:` z polami `port`, `module_count`, `light`, `output`, `cover`, `input` i `binary_sensor`, także z plików `!include`. Zachowaj dokładne nazwy i ID kanałów. Import używa tych samych identyfikatorów rejestru co poprzedni sterownik: `light.*` pozostają światłami, `output` przełącznikami, `cover` roletami, a `input` czujnikami `sensor.*` o wartościach 0/1/2/3 (kontakt/krótkie/długie naciśnięcie). Zachowane są nazwy użytkownika i przypisania pomieszczeń. Import nie edytuje pulpitów ani automatyzacji i nie zapisuje ustawień do modułów. Stare pole `cover.time` jest zachowane w mapowaniu, ale nie jest wysyłane do firmware. Oba sterowniki nie mogą równocześnie korzystać z jednego portu.

Zgodność konfiguracji YAML nie oznacza obsługi starego firmware modułów. Nowy protokół wymaga tekstowej identyfikacji modelu, obsługiwanej wersji aplikacji i poprawnej trasy. Gdy moduły nie odpowiadają lub wersja jest za stara, konfiguracja nie zostanie uznana za gotową. Nie należy omijać tej kontroli przez przypisanie modelu na podstawie samego adresu. W takim przypadku zachowaj starą instalację i wykonaj osobno autoryzowaną aktualizację modułów. Pierwsze wgranie bootloadera nadal wymaga ISP.

W panelu **GRYFEXPERT → Połączenie** przycisk **Sprawdź połączenie (odczyt)** odczytuje bieżące stany i pokazuje odpowiedzi poszczególnych modułów. Nie przełącza wyjść i nie zapisuje konfiguracji. Test odmawia działania w trakcie sesji serwisowej lub odzyskiwania Flash. Testy wydania wykonano na symulatorach komunikacji i rzeczywistym środowisku HA w CI. Odbiór fizycznego adaptera i modułów wymaga testu instalacyjnego.

## Instalacja — HA 2026.11 i nowszy (Marketplace)

Repozytorium integracji: **[GRYF-SMART/ha-gryfsmart](https://github.com/GRYF-SMART/ha-gryfsmart)**.

1. Jako administrator otwórz **Ustawienia → Marketplace → Dodaj z linku** i podaj `https://github.com/GRYF-SMART/ha-gryfsmart`. W razie prośby połącz GitHub.
2. Otwórz **GRYFSMART**, wybierz **0.3.19 lub nowszą** i kliknij **Zainstaluj**.
3. Uruchom Home Assistant ponownie. Panel **GRYFEXPERT** pojawi się po uruchomieniu integracji.

Marketplace zastępuje HACS od HA 2026.11. [Oficjalna dokumentacja](https://www.home-assistant.io/integrations/marketplace/).

Istniejąca sekcja `gryfsmart:` w YAML jest importowana automatycznie; zachowaj ją i nie twórz drugiego połączenia. Bez istniejącego YAML ani wpisu GRYFSMART dodaj integrację w **Ustawienia → Urządzenia i usługi**, wybierając Ethernet lub RS-232.

## Instalacja przez HACS — HA 2025.6–2026.10

1. W HACS otwórz menu ⋮ → **Custom repositories / Repozytoria niestandardowe**.
2. Dodaj `https://github.com/GRYF-SMART/ha-gryfsmart`, kategoria **Integration**.
3. Znajdź **GRYFSMART**, pobierz i uruchom ponownie Home Assistant.
4. Jeśli nie masz istniejącej sekcji `gryfsmart:` w YAML ani wpisu integracji, otwórz **Ustawienia → Urządzenia i usługi → Dodaj integrację → GRYFSMART**.
5. Wybierz Ethernet lub RS-232 i podaj parametry połączenia. Integracja wymaga HA 2025.6 lub nowszego.

Instalacja ręczna: rozpakuj ZIP z linku na górze i skopiuj katalog `custom_components/gryfsmart` do katalogu `config/custom_components/gryfsmart` w Home Assistant. Następnie uruchom HA ponownie. Istniejący YAML zostanie zaimportowany; integrację dodaj ręcznie tylko przy nowej instalacji.

## Połączenie i obsługa

ETH0606T: adres IP modułu, TCP **5000**. Aktualny firmware umożliwia równoległe połączenie konfiguratora przez 5002. RS-232: **115200, 8N1**, bez kontroli przepływu; użyj stałej ścieżki `/dev/serial/by-id/...` i udostępnij adapter maszynie/ kontenerowi HA.

Po wykryciu modułów integracja tworzy urządzenia i encje wejść, wyjść, rolet oraz dostępnych temperatur i regulatorów. Nazwy oraz grupy można zaimportować z projektu GRYFEXPERT. Flagi są zmiennymi wirtualnymi, oddzielnymi od przekaźników.

S0804: góra, dół, STOP, pozycja procentowa. **0% to zamknięcie, 100% otwarcie.** Po restarcie lub zmianie czasów pozycja może być nieznana; wykonaj pełny przejazd. Pozycja wynika z czasu ruchu, nie z czujnika położenia.

## Panel GRYFSMART

Karta `custom:gryfsmart-home-card` prezentuje urządzenia i pokoje; zasób JavaScript rejestrowany jest przez integrację. Zaimportuj nazwy/grupy z projektu, wybierz układ i dodaj kartę do pulpitu. Edytor reguł i akcji czasowych wymaga firmware obsługującego daną funkcję. Najpierw odczytaj konfigurację, a po zmianach zapisz ją do właściwego modułu.

[Protokół oraz znaczenie raportów](https://github.com/GRYF-SMART/gryfsmart-firmware/tree/main/PROTOKOL) · [Najnowsze HEX-y](https://github.com/GRYF-SMART/gryfsmart-firmware/tree/main/HEX)


## Zgodność integracji — 2026-11-28

RTI 2.23, HA 0.3.16 i GRYFEXPERT 0.5.87 obsługują osiem modeli i adresy 1–35. Poprawiono RulePulse w HA, odczyt histerezy 0 i walidację mieszanej magistrali. Firmware pozostaje bez zmian. [Pełna tabela komend, ograniczenia i instrukcja aktualizacji](https://github.com/GRYF-SMART/gryfsmart-firmware/blob/main/PROTOKOL/COMPATIBILITY.md).

[1. Aplikacja GRYFEXPERT](https://github.com/GRYF-SMART/gryfsmart-firmware/tree/main/GRYFSMART) · [2. GRYFSMART-Programator](https://github.com/GRYF-SMART/gryfsmart-firmware/tree/main/AKTUALIZATOR) · [3. Driver Home Assistant](https://github.com/GRYF-SMART/gryfsmart-firmware/tree/main/HOME-ASSISTANT) · [4. Driver RTI](https://github.com/GRYF-SMART/gryfsmart-firmware/tree/main/RTI) · [5. Instalator Bootloader](https://github.com/GRYF-SMART/gryfsmart-firmware/tree/main/BOOTLOADER) · [6. Protokół GRYFSMART](https://github.com/GRYF-SMART/gryfsmart-firmware/tree/main/PROTOKOL) · [7. System i moduły GRYFSMART](https://github.com/GRYF-SMART/gryfsmart-firmware/tree/main/SYSTEM)
