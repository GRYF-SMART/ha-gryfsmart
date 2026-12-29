# GRYFSMART dla Home Assistant

**[Pobierz najnowszą integrację 0.3.27 ZIP](https://github.com/GRYF-SMART/ha-gryfsmart/releases/download/v0.3.27/GRYFSMART-HomeAssistant-0.3.27.zip)**

| Wersja | Data publikacji | Pobieranie | Zmiany |
|---|---|---|---|
| **0.3.27** | 2026-12-29 | [Pobierz](https://github.com/GRYF-SMART/ha-gryfsmart/releases/download/v0.3.27/GRYFSMART-HomeAssistant-0.3.27.zip) | CHAIN2 w panelu i moście GRYFEXPERT. Obsługa S0804-OLD-1284. [Pełny opis](https://github.com/GRYF-SMART/ha-gryfsmart/releases/tag/v0.3.27) |
| **0.3.26** | 2026-12-29 | [Pobierz](https://github.com/GRYF-SMART/ha-gryfsmart/releases/download/v0.3.26/GRYFSMART-HomeAssistant-0.3.26.zip) | Home Assistant wykrywa bramki ETH0606T i ETH Mini 0404T w sieci lokalnej. Wyszukiwanie UDP odczytuje ustawienia bez zmiany adresów urządzeń. Każda gałąź ma własne połączenie. Moduły o takim samym ID na różnych gałęziach pozostają rozdzielone. ETH Mini 0404T udostępnia cztery wyjścia i cztery kanały temperatury. Wykrywanie UDP wymaga firmware Mini od wersji… [Pełny opis](https://github.com/GRYF-SMART/ha-gryfsmart/releases/tag/v0.3.26) |
| **0.3.24** | 2026-12-27 | [Pobierz](https://github.com/GRYF-SMART/ha-gryfsmart/releases/download/v0.3.24/GRYFSMART-HomeAssistant-0.3.24.zip) | W panelu GRYFEXPERT można włączyć monitoring GRYF360 bez edycji YAML. Wybierz połączenie, zaloguj się do chmury GRYFSMART i otwórz podgląd najnowszej wersji projektu. Sprawdź nazwę i moduły, a następnie wybierz Włącz monitoring. Przy istniejącym kluczu wybierz Mam już klucz. Weryfikacja obejmuje projekt i konto. Dotychczasowy pilotaż YAML ma zabezpieczenie… [Pełny opis](https://github.com/GRYF-SMART/ha-gryfsmart/releases/tag/v0.3.24) |

## Konfiguracja modułów przez Home Assistant

1. Najpierw zaktualizuj GRYFEXPERT, Programator oraz Instalator do aktualnego wydania. Oba narzędzia 2.0.41 są też dostępne w menu Narzędzia. Przed zamknięciem poprzedniej wersji zapisz projekt.
2. Do szybkiego zapisu przez most zainstaluj GRYF Driver 2.38 w projekcie RTI albo integrację Home Assistant 0.3.27. Po zmianie sterownika RTI trzeba wysłać projekt do procesora. GRYF ETH 2.1 to osobny driver dla sterowania przez sieć.
3. Aktualizacja bootloadera jest opcjonalna. Starsze zgodne wersje pozostają obsługiwane. Starsze narzędzia z zamkniętą listą wersji mogą odrzucić nowy bootloader. Przy pierwszej instalacji użyj USBasp dla AVR lub ST-LINK dla STM32.
4. W obu programach wybieraj dokładny model płytki. S0804-OLD-1284 współdzieli bootloader z S0804, lecz aplikacja ma inne mapowanie przekaźników. Dla ETH-Mini-0404T zachowano starsze identyfikatory instalacji.
5. Osiem sterowników RS-232 obsługuje CHAIN2 z powrotem do CHAIN1 przed zapisem. Konfigurator sprawdza trasę oraz odpowiedź Q. Skrót CHAIN1 w Discovery zachowuje zgodność ze starszymi klientami. Po rozpoczęciu zapisu tryb pozostaje stały. Przerwaną aktualizację dokończ na tym samym module. Nie odłączaj zasilania podczas zapisu.
6. ETH0606T od FW 44 i ETH-Mini-0404T przekazują szybki zapis z TCP do kolejnych modułów. W programie Sieć wybierz właściwą bramkę. Dla aktualizacji samej Mini użyj osobnego trybu GFN1 przez RS-232 albo TCP 5001, port roboczy to TCP 5002. ETH0606T zachowuje STK500v2 i GFN1.
7. Zakładka Informacje pokazuje ostatnią potwierdzoną wersję bootloadera i tryb zapisu w bieżącym połączeniu. Brak danych nie wywołuje przełączenia urządzenia do bootloadera.


### Bramki Ethernet i gałęzie instalacji · 0.3.27

1. Po aktualizacji przez HACS uruchom Home Assistant ponownie i odśwież przeglądarkę. Wybierz **Ustawienia → Urządzenia i usługi → Dodaj integrację → GRYFSMART → Wykryte bramki Ethernet**. Przy pierwszej konfiguracji otwórz ten kreator ręcznie. Po skonfigurowaniu integracji HA wyszukuje urządzenia także przy starcie i co 5 minut na włączonych interfejsach IPv4.
2. Wyszukiwanie używa **UDP 5001** w sieci lokalnej. Dla ETH-Mini-0404T wymaga firmware od wersji 11. Sprawdź model, IP i indywidualny MAC. Nadaj gałęzi nazwę, np. **Dom** lub **Garaż**, i zatwierdź połączenie. W razie braku odpowiedzi sprawdź sieć kontenera, VLAN i zaporę. Dostępne pozostają ręczne połączenia Ethernet oraz RS-232.
3. Dla każdej bramki skonfiguruj jeden wpis integracji. Domyślne porty sterowania to **TCP 5000 dla ETH0606T** oraz **TCP 5002 dla ETH-Mini-0404T**. Mini obsługuje jednego klienta TCP w danej chwili. Przed połączeniem zwolnij jego port, jeśli korzysta z niego RTI lub GRYFEXPERT. W każdej gałęzi Ethernet bramka ma ID 1, kolejne sterowniki mają ID 2–35. Te same ID w różnych gałęziach są niezależne.
4. Gdy bramka z indywidualnym MAC zmieni IP, sprawdź proponowany adres w HA i potwierdź zmianę istniejącego wpisu. Zachowasz identyfikatory encji, ich własne nazwy i automatyzacje. Nie usuwaj wcześniejszego połączenia. Integracja sprawdza model i MAC. Mini wymaga dostępu do UDP przy ponownym potwierdzeniu przypisanego MAC. Wspólny fabryczny MAC, konflikty i błędny DNS popraw w GRYFEXPERT dla Windows. MAC służy do dopasowania urządzenia i nie uwierzytelnia go. Korzystaj z zaufanej sieci lokalnej.
5. Otwórz **GRYFEXPERT** w pasku bocznym HA. Na karcie gałęzi sprawdzisz stan połączenia, model, IP i port, MAC, firmware oraz liczbę wykrytych modułów łącznie z bramką. Rozwiń gałąź, by zobaczyć poszczególne sterowniki. Wpisy bez załadowanej integracji sprawdzisz w **Urządzeniach i usługach**.

### Import projektu GRYFEXPERT

W panelu **GRYFEXPERT → Import projektu GRYFEXPERT** wybierz lokalny plik `.gryf.json` do 10 MB i kliknij **Pokaż podgląd importu**. Obsługiwane są projekty z jedną gałęzią oraz wielogałęziowe. Przed importem skonfiguruj odpowiednie połączenia w HA. Sprawdź dopasowanie po MAC, adresach, modelach i ID modułów. W razie potrzeby wskaż właściwą gałąź ręcznie. Brakujące lub sprzeczne przypisania wymagają wyjaśnienia przed zapisem.

Kliknij **Zatwierdź import do HA**. W projekcie wielogałęziowym HA przejmie nazwy gałęzi. Import przenosi nazwy modułów, obwodów i przypisania pomieszczeń w panelu GRYFSMART. Własne nazwy encji w HA mają pierwszeństwo. Podgląd wygasa po 5 minutach. Hasła, klucze i reguły pozostają na komputerze. Import nie zmienia adresów, pamięci EEPROM ani nastaw urządzeń. Bezpośrednie połączenie z RTI nie jest tworzone z pliku projektu.

### ETH-Mini-0404T

Od firmware 10 Mini udostępnia cztery wyjścia i cztery kanały pomiaru temperatury. Zaktualizuj integrację do 0.3.27. Publiczna wersja 0.3.24 nie rozpoznaje nowej nazwy urządzenia.

Panel **GRYFEXPERT** jest dostępny pod adresem `/gryfexpert`. Dotychczasowy adres `/gryfsmart-config` również działa.

### Monitoring GRYF360 · 0.3.24

1. Po aktualizacji integracji przez HACS uruchom Home Assistant ponownie i odśwież panel. Jako administrator otwórz **GRYFEXPERT**. W sekcji **GRYF360** przy właściwym połączeniu kliknij **Wybierz projekt w chmurze**.
2. Zaloguj się do chmury GRYFSMART kontem właściciela projektu. Wybierz **Pobierz listę projektów**, wskaż inwestycję i otwórz **Pobierz podgląd** najnowszej wersji. Sprawdź nazwę instalacji i wszystkie moduły.
3. Dla nowego projektu kliknij **Włącz monitoring** i potwierdź. Jeżeli klucz dla tej inwestycji już powstał w aplikacji, wybierz **Mam już klucz**, wklej go i kliknij **Połącz z kluczem**. Nie trzeba edytować plików YAML ani restartować HA po powiązaniu.
4. Sprawdź czas potwierdzonego raportu i pełnego skanu. W [GRYF360](https://retusz.home.pl/gryf360/app/) zaloguj się na to samo konto. Na telefonie w **Konto** włącz powiadomienia i wybierz **Wyślij test**.

Monitoring jest dobrowolny. Po włączeniu Home Assistant przekazuje do GRYF360 stan połączenia, ID, modele, wersje firmware, dostępność oraz dostępne liczniki restartów. Po wylogowaniu z chmury raportowanie działa dalej. Wybierz **Wstrzymaj monitoring**, aby je zatrzymać. Szczegóły zapisania klucza i zmiany listy modułów znajdziesz w [instrukcji chmury](CLOUD.md).

### Zdalne programowanie w GRYFEXPERT · 0.3.23

1. W **Regułach instalacji** wybierz moduły instalacji lub otwarty projekt chmury. Przy wielu instalacjach wybierz moduł w odpowiedniej sieci.
2. Rozwiń **Wykrywanie wejść** i kliknij **Wykrywaj wejścia**. Po komunikacie o nasłuchu naciśnij przycisk na miejscu. Przez 60 sekund HA pokazuje nowe zdarzenia z tej instalacji. Zwykłe naciśnięcie może wyzwolić istniejące reguły. Lista pokazuje do 24 ostatnich kombinacji modułu, wejścia i zdarzenia. Wybierz krótkie lub długie naciśnięcie, zwarcie albo rozwarcie zgodnie z raportami sprzętu.
3. Kliknij **Przejdź do wolnej reguły** przy wybranym zdarzeniu. HA sprawdzi kolejno pozycje 1–16 wykrytego modułu w wybranym źródle. Pominie skonfigurowane reguły, także wyłączone. Błąd odczytu przerywa wyszukiwanie. W szkicu reguła jest włączona i ma wybrane wejście oraz zdarzenie.
4. Wybierz akcje. Przyciski stanu, sterowanie roletami i suwaki działają od razu na fizyczne wyjścia. W projekcie chmurowym test wymaga osobnego włączenia **Testuj wyjścia online** i zgodności modelu oraz ID. Test nie zmienia szkicu. Zapis reguły do modułu i zapis nowej wersji w chmurze pozostają oddzielne.
5. W sekcji połączenia rozwiń **Historia błędów komunikacji**. Filtruj po module. HA zachowuje ostatnie 500 błędów na instalację, również po restarcie. Bufor zapisuje się co 30 s przy zmianach i przy wyładowaniu. Nagła utrata zasilania może utracić ostatnie wpisy. Wynik dotyczy kolejnej próby w tym samym cyklu. Zapisów do urządzeń nie ponawiamy automatycznie. Argumenty poleceń spoza listy dozwolonych odczytów, treść komunikacji serwisowej i dane chmury nie trafiają do historii.

### Audyt instalacji · 0.3.22

Po wymianie samego katalogu `custom_components/gryfsmart` zachowaj kopię poprzedniej wersji poza katalogiem integracji. Sprawdź konfigurację HA, uruchom ponownie Core i odśwież przeglądarkę. W panelu GRYFEXPERT rozwiń **Audyt reguł i monitor komunikacji**. Funkcje są dostępne dla administratora.

1. Wybierz moduł lub całą instalację i rozpocznij audyt. Odczyt w tle zajmuje magistralę kolejno dla poszczególnych modułów i może opóźniać odświeżanie stanów. Nie uruchamiaj go w trakcie prac serwisowych. Przerwane lub niekompletne odczyty wymagają powtórzenia. Wyniki są przechowywane do kolejnego audytu lub przeładowania integracji.
2. Pobierz wyniki albo porównaj je z plikiem .gryf.json lub otwartym podglądem Cloud. Porównanie sprawdza model, pozycję, firmware, czasy wejść i rolet i konfiguracje 16 reguł. Sprawdź również warunki, flagi i timery przed oceną możliwych konfliktów. Brak akcji slotu może być celowy. Audyt niczego nie wysyła do EEPROM.
3. Rejestrację włącz ręcznie. Wybrane ramki odczytu ASCII i HEX pozostają w pamięci do nadpisania lub restartu. Limit wynosi 1500 ramek, widok i eksport obejmują ostatnie 500 po filtrowaniu. Rejestracja zatrzyma się po 24 h. Parametry połączenia, sesje serwisowe i nazwy są pomijane. Eksport może ujawniać logikę działania domu. Traktuj go jako prywatny. Korelacja WE i WY w obrębie 2 sekund jest wskazówką.
4. Czujnik **Komunikacja** pokazuje stan połączenia. Statystyki obejmują wybrane odczyty AT z bieżącej i 23 poprzednich godzin od startu integracji. Liczniki prób według polecenia są liczone od uruchomienia. Brak Find nie wyklucza działania WY. Discovery i Info pomagają rozpoznać moduł, zapis reguły wymaga Find.
5. Odczytaj regułę, sprawdź różnice i potwierdź zapis oddzielnie. HA przechowuje jedną poprzednią wersję na moduł i numer reguły. Można ją wczytać do formularza. Zmiana slotu odtwarza cały zestaw slotów. Po SaveOK HA ponownie odczytuje bieżącą regułę. Odczyt nie potwierdza trwałości po utracie zasilania.

Akcja administratora `gryfsmart.inspect_installation` przyjmuje opcjonalnie `entry_id` i `module_id`. Tryby `scan`, `summary`, `details`, `fingerprints` dotyczą audytu, a `start`, `stop`, `report` dotyczą monitora. Rejestracja dotyczy całej instalacji. Filtr ID ogranicza raport.

### Diagnostyka GRYFEXPERT w HA · 0.3.21

Po wykonaniu kopii integracji zainstaluj aktualizację przez HACS lub podmień cały katalog `custom_components/gryfsmart` z ZIP. Zrestartuj Home Assistant i odśwież przeglądarkę. Nie usuwaj istniejącego wpisu integracji ani mapowań YAML. Powrót do poprzedniego wydania wymaga przywrócenia katalogu z kopii oraz ponownego uruchomienia HA.

- Otwórz **GRYFEXPERT → Połączenie z modułami**. Tabela pokazuje ostatni odczyt. **Sprawdź połączenie (odczyt)** odpytuje całą magistralę. Liczba odpowiedzi obejmuje też moduły dostępne częściowo. Wybierz ID, aby sprawdzić tylko jeden moduł, wyjścia albo PWM. Czas odpowiedzi dotyczy ostatniego potwierdzonego zapytania. TX i RX są ostatnimi licznikami przepełnień raportowanymi przez urządzenie dla danego portu. Brak raportu nie oznacza zera.
- Nieudane odczyty cykliczne są ponawiane po krótkiej przerwie i po sprawdzeniu innych modułów. Brak odpowiedzi jednej funkcji nie ukrywa pozostałych. Po powrocie komunikacji poprawne odczyty przywracają dostępność. Pomiary temperatury wymagają podłączonego czujnika. Sterowanie, zapisy i restart są wysyłane jednokrotnie.
- **Odczytaj adres po pozycji** sprawdza zapisaną pozycję w CHAIN1 przez Discovery, bez nadawania ID. Przy bramce jej własny adres jest odczytywany bezpośrednio. Inny model lub adres blokuje zapis do wskazanego modułu. Sprawdź kolejność i okablowanie, a następnie ponów odczyt pozycji. Ten test nie potwierdza unikalności numeru seryjnego.
- **Odczytaj historię restartów** pokazuje dane dostępne w firmware. **Restartuj wybrany moduł** wymaga potwierdzenia, sprawdza tożsamość przed operacją i po niej. Wyjścia mogą chwilowo zgasnąć, a niezapisane zmiany w RAM mogą zostać utracone. Nie ponawiaj restartu po utracie potwierdzenia bez sprawdzenia historii. Diagnostyka wymaga administratora i jest blokowana podczas sesji serwisowej oraz odzyskiwania Flash.
- Diagnostyka ręczna obsługuje odpowiedzi `O=` oraz `o=` dla GetOut i `INFO=` oraz `ID=` dla Info. Asynchroniczny raport IOERROR jest rejestrowany oddzielnie.

### LED0812-STM · od 0.3.20

1. Użyj modułu `LED0812-STM` z firmware od 1 i unikalnym ID 1–35. W łańcuchu za ETH0606T adres 1 zajmuje bramka. Po aktualizacji integracji przez HACS uruchom Home Assistant ponownie. Jeśli moduł został dołączony później, wybierz przycisk **Wykryj moduły ponownie** w integracji GRYFSMART.
2. HA tworzy 8 wejść z obsługą zwarcia, rozwarcia oraz krótkiego i długiego naciśnięcia, a także 12 świateł PWM. Sekcje J2, J7 i J10 odpowiadają kanałom 1–4, 5–8 i 9–12. Włączenie kanału bez jasności przywraca zapamiętany poziom. Akcja `light.turn_on` obsługuje `brightness_pct` oraz `transition` od 0 do 5 s z krokiem 0,1 s. Poziom bieżący, docelowy i stan rampy pochodzą z raportu modułu.
3. Dla taśmy wielokanałowej otwórz **Ustawienia → Urządzenia i usługi → GRYFSMART → urządzenie LED → Encje**. Pokaż wyłączone encje i włącz tylko grupy zgodne z okablowaniem. **RGBW 1–4** używa kolejno R, G, B i W. **CCT** łączy pary 1–2, 3–4, 5–6, 7–8, 9–10 lub 11–12. Pierwsze wyjście pary zasila biel zimną, drugie ciepłą. Suwak 2700–6500 K wyznacza proporcję liniową. Faktyczna barwa zależy od taśmy. Ustawienie 5550 K przy 80% daje 60% bieli zimnej i 20% ciepłej. Grupa wysyła jedną komendę PWMGroup. Nie używaj na tych samych kanałach równocześnie RGBW i CCT. Do scen wybierz grupę albo jej kanały osobno. Po restarcie HA pierwsze włączenie zgaszonej grupy bez parametrów używa białego W lub równych udziałów CCT.
4. W panelu **GRYFEXPERT → Reguły instalacji** wybierz moduł, źródło i regułę 1–16. Każdy kanał ma osobną akcję, poziom i rampę. Do sterowania innym LED wybierz rodzaj slotu **Kanał LED 0812 STM**, ID i kanał 1–12. Ten typ slotu wymaga modułu LED po obu stronach. Suwaki online w trybie sprzętowym działają od razu. Zapis konfiguracji do Flash modułu utrwala również pozostałe ustawienia i pamięć PWM. Zapis wersji projektu w chmurze pozostawia sprzęt bez zmian. Projekty GRYFEXPERT z 12 nazwami wyjść i przypisaniami pomieszczeń można importować również z pliku.
5. Przy blokadzie sekcji sprawdź przyczynę zadziałania zabezpieczenia. Po jej usunięciu użyj **Wyłącz** na pojedynczym kanale tej sekcji. Integracja nie ponawia odrzuconych zapisów. Firmware 1 przeznaczono do prób stanowiskowych. Testy integracji obejmują emulator ARM i symulowaną magistralę. Aktualizację firmware LED wykonuj zgodnym programatorem GRYFSMART lub GRYFEXPERT dla Windows. Panel HA nie wgrywa firmware STM32.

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

W linii z [ETH-Mini-0404T](https://github.com/GRYF-SMART/gryfsmart-firmware/blob/main/SYSTEM/ETH-Mini-0404T.md) bramka zajmuje **ID 1**, a dalsze moduły mają **ID 2–35**. Dla bezpośredniego połączenia TCP ustaw adres bramki i port **5002**. Bramka przyjmuje jednego klienta TCP. Przed serwisem bezpośrednim zwolnij jej połączenie z Home Assistant lub skorzystaj z mostu serwisowego w integracji.

1. Udostępnij adapter USB/RS-232 systemowi Home Assistant. W integracji GRYFSMART wybierz RS-232 i stałą ścieżkę `/dev/serial/by-id/...`. Parametry portu to 115200 bit/s, 8N1, bez kontroli przepływu. Most może też używać istniejącego połączenia integracji z ETH0606T lub ETH-Mini-0404T.
2. Otwórz **Ustawienia → Urządzenia i usługi → GRYFSMART → Konfiguruj → GRYFEXPERT — most serwisowy**. Włącz most, wybierz wolny port TCP, domyślnie **4212**, identyfikator, domyślnie **HA-1**, i klucz parowania złożony z 32 znaków hex. Zachowaj wygenerowany losowy klucz. Każda instancja integracji wymaga własnego portu.
3. W GRYFEXPERT wybierz **Home Assistant**. Podaj adres komputera HA, np. `homeassistant.local`, port mostu, identyczny identyfikator oraz klucz. Port 4212 jest oddzielny od portu panelu HA 8123. Jeżeli HA działa w kontenerze, udostępnij również port mostu w konfiguracji sieci kontenera.
4. Wybierz **Połącz**, następnie rozpoznaj moduły i odczytaj konfigurację. Dostępne są konfiguracja reguł, nazwy i zapis konfiguracji. Aby wgrać firmware, wybierz moduł, otwórz **Informacje → Oprogramowanie modułu**, pobierz zweryfikowany HEX z GitHub lub wskaż lokalny plik i wybierz **Aktualizuj soft**. Potwierdź wybrany model i pozycję. Zapis wyłącza wyjścia modułu i wymaga ciągłego zasilania.
5. Zapisz projekt i wybierz **Rozłącz**. HA ponownie otworzy połączenie, sprawdzi tożsamość modułu i odczyta nazwy oraz stany. Po zmianie adresów lub składu sieci wykonaj ponowne wykrywanie w HA.

Podczas sesji tylko GRYFEXPERT korzysta z komunikacji. HA wstrzymuje odpytywanie, a próba sterowania z HA zwraca błąd sesji serwisowej. Takie komendy nie są odkładane do późniejszego wykonania. Encje modułów są tymczasowo niedostępne. Czujnik diagnostyczny **GRYFEXPERT — sesja serwisowa** pokazuje `disabled`, `ready`, `active`, `flashing` lub `recovery_required`. Drugi klient otrzymuje odmowę. Utrata połączenia lub brak heartbeat przez 8 sekund kończy sesję. Po konfiguracji HA przywraca odczyty. Jeżeli rozpoczęto Flash, trwała blokada pozostaje aktywna również po restarcie HA. Połącz ponownie GRYFEXPERT, wybierz ten sam moduł i ponów wgrywanie od początku. Zakończenie wymaga potwierdzenia CRC całego obrazu, startu aplikacji i jej tożsamości. Samo rozłączenie lub restart nie usuwa blokady. Nie zmieniaj kolejności modułów ani ich adresów w trakcie odzyskiwania. Wyładowanie integracji i zatrzymanie HA zamykają sesję oraz serwer mostu.

Flash przez most HA obsługuje **R0806T, R0808 i S0804** z bootloaderem **v11-chain1 lub v13-chain1-jtag-off**, S0804 także **v12-chain1-led-on**, **S0804-OLD** z **v1-s0804-old** oraz **R0806T-OLD** z **v12–v15-old644p**. Pierwsza instalacja bootloadera AVR wymaga ISP/USBasp. Obsługiwane są adapter przy HA i trasowanie do tych modułów przez ETH0606T lub ETH-Mini-0404T. Firmware samych bramek ETH oraz R0808-STM aktualizuj dotychczasową obsługiwaną metodą. Zwykły terminal nie udostępnia operacji Flash. Komendy CHAIN zapisu są dopuszczane wyłącznie w uzgodnionej sesji i dla przypisanego celu.

Most TCP przesyła klucz i komendy bez szyfrowania. Korzystaj z zaufanej sieci lokalnej lub VPN, bez przekierowania portu do Internetu. Zmiana klucza lub wyłączenie mostu w opcjach przeładowuje integrację i kończy dotychczasową sesję.

### Migracja starszej konfiguracji YAML

Przed zastąpieniem starego sterownika wykonaj pełną kopię zapasową HA. Wersja 0.3.18 importuje istniejącą sekcję `gryfsmart:` z polami `port`, `module_count`, `light`, `output`, `cover`, `input` i `binary_sensor`, także z plików `!include`. Zachowaj dokładne nazwy i ID kanałów. Import używa tych samych identyfikatorów rejestru co poprzedni sterownik: `light.*` pozostają światłami, `output` przełącznikami, `cover` roletami, a `input` czujnikami `sensor.*` o wartościach 0/1/2/3 (kontakt/krótkie/długie naciśnięcie). Zachowane są nazwy użytkownika i przypisania pomieszczeń. Import nie edytuje pulpitów ani automatyzacji i nie zapisuje ustawień do modułów. Stare pole `cover.time` jest zachowane w mapowaniu, ale nie jest wysyłane do firmware. Oba sterowniki nie mogą równocześnie korzystać z jednego portu.

Zgodność konfiguracji YAML nie oznacza obsługi starego firmware modułów. Nowy protokół wymaga tekstowej identyfikacji modelu, obsługiwanej wersji aplikacji i poprawnej trasy. Gdy moduły nie odpowiadają lub wersja jest za stara, konfiguracja nie zostanie uznana za gotową. Nie należy omijać tej kontroli przez przypisanie modelu na podstawie samego adresu. W takim przypadku zachowaj starą instalację i wykonaj osobno autoryzowaną aktualizację modułów. Pierwsze wgranie bootloadera nadal wymaga ISP.

W panelu **GRYFEXPERT → Połączenie** przycisk **Sprawdź połączenie (odczyt)** odczytuje bieżące stany i pokazuje odpowiedzi poszczególnych modułów. Nie przełącza wyjść i nie zapisuje konfiguracji. Test odmawia działania w trakcie sesji serwisowej lub odzyskiwania Flash. Testy wydania wykonano na symulatorach komunikacji i rzeczywistym środowisku HA w CI. Odbiór fizycznego adaptera i modułów wymaga testu instalacyjnego.

## Instalacja — HA 2026.11 i nowszy (Marketplace)

Repozytorium integracji: **[GRYF-SMART/ha-gryfsmart](https://github.com/GRYF-SMART/ha-gryfsmart)**.

1. Jako administrator otwórz **Ustawienia → Marketplace → Dodaj z linku** i podaj `https://github.com/GRYF-SMART/ha-gryfsmart`. W razie prośby połącz GitHub.
2. Otwórz **GRYFSMART**, wybierz **0.3.22 lub nowszą** i kliknij **Zainstaluj**.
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

[1. Aplikacja GRYFEXPERT](https://github.com/GRYF-SMART/gryfsmart-firmware/tree/main/GRYFSMART) · [2. GRYFSMART-Programator](https://github.com/GRYF-SMART/gryfsmart-firmware/tree/main/AKTUALIZATOR) · [3. Driver Home Assistant](https://github.com/GRYF-SMART/gryfsmart-firmware/tree/main/HOME-ASSISTANT) · [4. Driver RTI](https://github.com/GRYF-SMART/gryfsmart-firmware/tree/main/RTI) · [GRYF ETH Driver](https://github.com/GRYF-SMART/gryfsmart-firmware/blob/main/RTI/GRYF-ETH.md) · [5. Instalator Bootloader](https://github.com/GRYF-SMART/gryfsmart-firmware/tree/main/BOOTLOADER) · [6. Protokół GRYFSMART](https://github.com/GRYF-SMART/gryfsmart-firmware/tree/main/PROTOKOL) · [7. System i moduły GRYFSMART](https://github.com/GRYF-SMART/gryfsmart-firmware/tree/main/SYSTEM)
