# Zgodność integracji Home Assistant 0.3.26

## Wersja 0.3.27 · aktualizacje CHAIN2

Panel HA oraz most GRYFEXPERT 0.5.135 obsługują CHAIN1 i CHAIN2 dla R0806T, R0808, S0804, R0806T-OLD, S0804-OLD, S0804-OLD-1284, R0808-STM i LED0812-STM. Dla S0804-OLD-1284 używaj jego własnej aplikacji i wspólnego bootloadera S0804. Bramka ETH0606T wymaga FW 44 lub nowszego dla szybkiego przekazywania. ETH-Mini-0404T zachowuje identyfikatory encji starszej instalacji. Własne aktualizacje bramek wykonuje Programator.

Zainstaluj nowe oprogramowanie klienta i mostu przed wymianą bootloadera. Przy zgodnym starszym bootloaderze pozostaje CHAIN1. Wybór następuje przed rozpoczęciem zapisu. Utrata potwierdzenia fragmentu powoduje ponowienie całego bloku. Po przerwaniu dokończ zapis tego samego modułu. Zwolnienie blokady wymaga potwierdzenia CRC, startu aplikacji i jej tożsamości.

### Bramki Ethernet i gałęzie instalacji · 0.3.26

1. Po aktualizacji przez HACS uruchom Home Assistant ponownie i odśwież przeglądarkę. Wybierz **Ustawienia → Urządzenia i usługi → Dodaj integrację → GRYFSMART → Wykryte bramki Ethernet**. Przy pierwszej konfiguracji otwórz ten kreator ręcznie. Po skonfigurowaniu integracji HA wyszukuje urządzenia także przy starcie i co 5 minut na włączonych interfejsach IPv4.
2. Wyszukiwanie używa **UDP 5001** w sieci lokalnej. Dla ETH-Mini-0404T wymaga firmware od wersji 11. Sprawdź model, IP i indywidualny MAC. Nadaj gałęzi nazwę, np. **Dom** lub **Garaż**, i zatwierdź połączenie. W razie braku odpowiedzi sprawdź sieć kontenera, VLAN i zaporę. Dostępne pozostają ręczne połączenia Ethernet oraz RS-232.
3. Dla każdej bramki skonfiguruj jeden wpis integracji. Domyślne porty sterowania to **TCP 5000 dla ETH0606T** oraz **TCP 5002 dla ETH-Mini-0404T**. Mini obsługuje jednego klienta TCP w danej chwili. Przed połączeniem zwolnij jego port, jeśli korzysta z niego RTI lub GRYFEXPERT. W każdej gałęzi Ethernet bramka ma ID 1, kolejne sterowniki mają ID 2–35. Te same ID w różnych gałęziach są niezależne.
4. Gdy bramka z indywidualnym MAC zmieni IP, sprawdź proponowany adres w HA i potwierdź zmianę istniejącego wpisu. Zachowasz identyfikatory encji, ich własne nazwy i automatyzacje. Nie usuwaj wcześniejszego połączenia. Integracja sprawdza model i MAC. Mini wymaga dostępu do UDP przy ponownym potwierdzeniu przypisanego MAC. Wspólny fabryczny MAC, konflikty i błędny DNS popraw w GRYFEXPERT dla Windows. MAC służy do dopasowania urządzenia i nie uwierzytelnia go. Korzystaj z zaufanej sieci lokalnej.
5. Otwórz **GRYFEXPERT** w pasku bocznym HA. Na karcie gałęzi sprawdzisz stan połączenia, model, IP i port, MAC, firmware oraz liczbę wykrytych modułów łącznie z bramką. Rozwiń gałąź, by zobaczyć poszczególne sterowniki. Wpisy bez załadowanej integracji sprawdzisz w **Urządzeniach i usługach**.

### Import projektu GRYFEXPERT

W panelu **GRYFEXPERT → Import projektu GRYFEXPERT** wybierz lokalny plik `.gryf.json` do 10 MB i kliknij **Pokaż podgląd importu**. Obsługiwane są projekty z jedną gałęzią oraz wielogałęziowe. Przed importem skonfiguruj odpowiednie połączenia w HA. Sprawdź dopasowanie po MAC, adresach, modelach i ID modułów. W razie potrzeby wskaż właściwą gałąź ręcznie. Brakujące lub sprzeczne przypisania wymagają wyjaśnienia przed zapisem.

Kliknij **Zatwierdź import do HA**. W projekcie wielogałęziowym HA przejmie nazwy gałęzi. Import przenosi nazwy modułów, obwodów i przypisania pomieszczeń w panelu GRYFSMART. Własne nazwy encji w HA mają pierwszeństwo. Podgląd wygasa po 5 minutach. Hasła, klucze i reguły pozostają na komputerze. Import nie zmienia adresów, pamięci EEPROM ani nastaw urządzeń. Bezpośrednie połączenie z RTI nie jest tworzone z pliku projektu.

### ETH-Mini-0404T · 0.3.25

1. W Home Assistant wybierz **Ustawienia → Urządzenia i usługi → Dodaj integrację → GRYFSMART → Ethernet**. Wpisz IP bramki i port **5002**. Każda gałąź wymaga oddzielnego wpisu integracji. Dla ETH0606T pozostaje port **5000**.
2. **ETH-Mini-0404T** z firmware 10 ma zawsze **ID 1**. Kolejnym sterownikom nadaj w GRYFEXPERT adresy **2–35**. Integracja odczytuje identyfikatory i nie zmienia adresów. Mini obsługuje jednego klienta TCP jednocześnie. Przed połączeniem zwolnij port zajęty przez RTI albo GRYFEXPERT.
3. Po wykryciu Mini dostępne są cztery przełączniki i cztery czujniki temperatury. Przy uruchomieniu, po wznowieniu połączenia i podczas cyklicznego odczytu HA pyta o stany wyjść i każdy czujnik. Zmiany odbiera też na bieżąco. Utrata czujnika oznacza niedostępność tylko jego pomiaru. Wartość 0 °C jest prawidłowym odczytem.
4. Starsze identyfikatory ETH-Mini-GATE od firmware 9 oraz ETH-Mini-4T od firmware 1 zachowują obsługę czterech wyjść i czterech czujników. Wcześniejsze wersje ETH-Mini-GATE działają jako bramka. Po zmianie firmware przeładuj wpis integracji, aby ponownie rozpoznać model i utworzyć encje. Aktualizację samego Mini wykonaj programatorem GRYFSMART.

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
- Przy odczycie reguły po trzech nieudanych próbach Find panel może potwierdzić ID i model przez Discovery na zapisanej pozycji. Zapis reguły wymaga bezpośredniej odpowiedzi Find i sprawdzenia, czy reguła się nie zmieniła.
- **Odczytaj adres po pozycji** sprawdza zapisaną pozycję w CHAIN1 przez Discovery, bez nadawania ID. Przy bramce jej własny adres jest odczytywany bezpośrednio. Inny model lub adres blokuje zapis do wskazanego modułu. Sprawdź kolejność i okablowanie, a następnie ponów odczyt pozycji. Ten test nie potwierdza unikalności numeru seryjnego.
- **Odczytaj historię restartów** pokazuje dane dostępne w firmware. **Restartuj wybrany moduł** wymaga potwierdzenia, sprawdza tożsamość przed operacją i po niej. Wyjścia mogą chwilowo zgasnąć, a niezapisane zmiany w RAM mogą zostać utracone. Nie ponawiaj restartu po utracie potwierdzenia bez sprawdzenia historii. Diagnostyka wymaga administratora i jest blokowana podczas sesji serwisowej oraz odzyskiwania Flash.
- Diagnostyka ręczna obsługuje odpowiedzi `O=` oraz `o=` dla GetOut i `INFO=` oraz `ID=` dla Info. Asynchroniczny raport IOERROR jest rejestrowany oddzielnie.

### LED0812-STM · od 0.3.20

1. Użyj modułu `LED0812-STM` z firmware od 1 i unikalnym ID 1–35. W łańcuchu za ETH0606T adres 1 zajmuje bramka. Po aktualizacji integracji przez HACS uruchom Home Assistant ponownie. Jeśli moduł został dołączony później, wybierz przycisk **Wykryj moduły ponownie** w integracji GRYFSMART.
2. HA tworzy 8 wejść z obsługą zwarcia, rozwarcia oraz krótkiego i długiego naciśnięcia, a także 12 świateł PWM. Sekcje J2, J7 i J10 odpowiadają kanałom 1–4, 5–8 i 9–12. Włączenie kanału bez jasności przywraca zapamiętany poziom. Akcja `light.turn_on` obsługuje `brightness_pct` oraz `transition` od 0 do 5 s z krokiem 0,1 s. Poziom bieżący, docelowy i stan rampy pochodzą z raportu modułu.
3. Dla taśmy wielokanałowej otwórz **Ustawienia → Urządzenia i usługi → GRYFSMART → urządzenie LED → Encje**. Pokaż wyłączone encje i włącz tylko grupy zgodne z okablowaniem. **RGBW 1–4** używa kolejno R, G, B i W. **CCT** łączy pary 1–2, 3–4, 5–6, 7–8, 9–10 lub 11–12. Pierwsze wyjście pary zasila biel zimną, drugie ciepłą. Suwak 2700–6500 K wyznacza proporcję liniową. Faktyczna barwa zależy od taśmy. Ustawienie 5550 K przy 80% daje 60% bieli zimnej i 20% ciepłej. Grupa wysyła jedną komendę PWMGroup. Nie używaj na tych samych kanałach równocześnie RGBW i CCT. Do scen wybierz grupę albo jej kanały osobno. Po restarcie HA pierwsze włączenie zgaszonej grupy bez parametrów używa białego W lub równych udziałów CCT.
4. W panelu **GRYFEXPERT → Reguły instalacji** wybierz moduł, źródło i regułę 1–16. Każdy kanał ma osobną akcję, poziom i rampę. Do sterowania innym LED wybierz rodzaj slotu **Kanał LED 0812 STM**, ID i kanał 1–12. Ten typ slotu wymaga modułu LED po obu stronach. Suwaki online w trybie sprzętowym działają od razu. Zapis konfiguracji do Flash modułu utrwala również pozostałe ustawienia i pamięć PWM. Zapis wersji projektu w chmurze pozostawia sprzęt bez zmian. Projekty GRYFEXPERT z 12 nazwami wyjść i przypisaniami pomieszczeń można importować również z pliku.
5. Przy blokadzie sekcji sprawdź przyczynę zadziałania zabezpieczenia. Po jej usunięciu użyj **Wyłącz** na pojedynczym kanale tej sekcji. Integracja nie ponawia odrzuconych zapisów. Firmware 1 przeznaczono do prób stanowiskowych. Testy integracji obejmują emulator ARM i symulowaną magistralę. Aktualizację firmware LED wykonuj zgodnym programatorem GRYFSMART lub GRYFEXPERT dla Windows. Panel HA nie wgrywa firmware STM32.

## Wspólna baza HA 0.3.16 / RTI 2.23 / GRYFEXPERT 0.5.87

Aktualizacja integracji nie wymaga nowego HEX, jeśli moduły mają już poniższe wersje. Nie zmieniono firmware. Wersje odczytaj z urządzeń; numer zapisany w projekcie może być nieaktualny.

| Model | Zweryfikowane firmware |
|---|---|
| R0806T | 39 |
| R0808 | 38 |
| S0804 | 39 |
| S0804-OLD-1284 | 42 |
| ETH0606T | 37 |
| R0806T-OLD | 11 |
| S0804-OLD | 2 |
| R0808-STM | 4 |
| ETH-Mini-0404T | 10 |
| ETH-Mini-GATE | 4 jako bramka, 9 z wyjściami i temperaturami |
| ETH-Mini-4T | 1 |

## Magistrala i topologia

Komendy adresowane ID 1–35 przechodzą przez moduły przelotowe niezależnie od ich typu i kolejności, przy unikalnych adresach i powyższych firmware. Limit ramki: 199 znaków ASCII bez CR. RS-232: 115200, 8N1. Odwrócenie lub przebudowa łańcucha wymaga poprawnego połączenia par portów i ponownego odczytu pozycji przed aktualizacją CHAIN1.
ETH0606T i ETH-Mini-0404T rozpoczynają gałąź pod ID 1. Skan CHAIN1 liczy pozycje od pierwszego sterownika za bramką. Search uwzględnia bramkę w numeracji. Mini obsługuje jednego klienta TCP na domyślnym porcie 5002. ETH0606T ma domyślnie port 5000 i serwisowy 5002. Dwie integracje nie powinny równocześnie zmieniać tej samej konfiguracji modułu.
Kolejność wykonywania poleceń nadal ma znaczenie (np. ON i toggle). Transport nie zapewnia bezstratnej obsługi dowolnego przeciążenia. Wymagane są kolejkowanie, potwierdzenia zapisu i odczyt kontrolny; po niepewnym wyniku nie powtarzaj automatycznie mutacji.

## Zmiany

- HA: RulePulse bez sumy kontrolnej, THERM z histerezą 0, aktualne modele i możliwości, timery przez mieszane modele, akcje rolety 9/8/10, pojedynczy slot S0804-OLD, odczyt GetOut w R0806T-OLD 11, flagi jako osobne encje oraz warunki flag i harmonogramy w edytorze reguł.
- RTI: 35 slotów z zachowanymi istniejącymi identyfikatorami i GUID; modele 7=R0806T-OLD, 8=S0804-OLD, 9=R0808-STM, 10=ETH-Mini-GATE. OLD nie dostaje komend lokalnego PWM/flag, S0804-OLD nie dostaje pozycji procentowej. Wybór modułu regulatora RTI obejmuje również ID 26–35.
- GRYFEXPERT: eksport nazw do RTI dla wszystkich modeli i ID 1–35; zachowane starsze mapowanie STM jako R0808 i typy RTI 2/3.

## Polecenia zaawansowane

HA: akcja administratora `gryfsmart.protocol_command`, pola `entry_id`, `module_id`, `command`, `parameters` (lista). Opcjonalna odpowiedź zawiera wysłaną komendę i odebrane ramki. Integracja dodaje ID i właściwą sumę; użytkownik ich nie dopisuje. Funkcja wymaga firmware z tabeli.
RTI: funkcja `Komenda protokołu` / `ProtocolCommand(ID, nazwa, parametryCSV)`. Wcześniej musi zostać odebrane Find modułu. Zmienne `ProtocolLastCommand`, `ProtocolLastResponse`, `ProtocolCommandStatus` pokazują kolejkę i ostatnią odebraną ramkę. Przyjęcie do kolejki nie jest potwierdzeniem wykonania w module. Własne makra konfiguracyjne muszą czekać na potwierdzenie i sprawdzać odczyt.
Przykład HA: command `RulePulse`, module_id `1`, parameters `[1,1,2,1,5,0]` daje `AT+RulePulse=1,1,1,2,1,5,0`. Przykład RTI: `ProtocolCommand(1,"RTCSet","1795777200")`. RTC i harmonogramy są funkcją STM; zapis konfiguracji EEPROM jest osobnym poleceniem SaveConfig.
S0804-OLD ma jeden slot zdalny i nie ma procentowego pozycjonowania ani RolTimed. R0806T-OLD nie udostępnia odczytu reguł; konfiguracja przez GRYFEXPERT lub jawne komendy zapisu. Historyczna bramka ETH-Mini-GATE bez lokalnych kanałów nie udostępnia wejść ani wyjść. ETH-Mini-0404T obsługuje cztery wyjścia i cztery pomiary. Lokalny regulator RTI i termostat zapisany w module to dwie różne funkcje; nie przypisuj obu do tego samego wyjścia bez świadomej koordynacji.

| Komenda | Parametry po ID, przed sumą | Suma | Odpowiedź | Modele |
|---|---|---|---|---|
| Find | brak | none | AT+Find | R0806T, R0808, S0804, ETH0606T, R0806T-OLD, S0804-OLD, R0808-STM, ETH-Mini-GATE, ETH-Mini-0404T |
| RST | brak | none | ResetOK | R0806T, R0808, S0804, ETH0606T, R0806T-OLD, S0804-OLD, R0808-STM |
| ResetStats | brak | none | RESET | R0806T, R0808, S0804, ETH0606T, R0806T-OLD, S0804-OLD, R0808-STM |
| Info | brak | none | INFO | R0806T, R0808, S0804, ETH0606T, S0804-OLD, R0808-STM |
| Factory | brak | none | FACTORY | R0806T, R0808, S0804, ETH0606T, S0804-OLD, R0808-STM |
| Loop | brak | none | LOOP | R0806T, R0808, S0804, ETH0606T, S0804-OLD, R0808-STM |
| LoopReset | brak | none | LoopOK | R0806T, R0808, S0804, ETH0606T, S0804-OLD, R0808-STM |
| GetOut | brak | none | O | R0806T, R0808, ETH0606T, R0806T-OLD, R0808-STM, ETH-Mini-0404T |
| GetInputs | brak | none | I | R0806T, R0808, S0804, ETH0606T, S0804-OLD, R0808-STM |
| SetOut | 4, 6 lub 8 akcji (po jednej na wyjście, 0 bez zmian, 1 ON, 2 OFF, 3 toggle) | none | RuleOK | R0806T, R0808, ETH0606T, R0806T-OLD, R0808-STM, ETH-Mini-0404T |
| Pulse | wyjście,ticks_0.1s[,restart] | none | RuleOK | R0806T, R0808, ETH0606T, R0806T-OLD, R0808-STM, ETH-Mini-0404T |
| Timed | wyjście,tryb,opóźnienie_0.1s,czas_ON_0.1s,restart | none | RuleOK | R0806T, R0808, R0808-STM |
| Rule | nr_reguły,włączona,zdarzenia_wejść…,akcje_lokalne… (roleta: akcja,parametr) | sum | RuleOK | R0806T, R0808, S0804, ETH0606T, R0806T-OLD, S0804-OLD, R0808-STM |
| GetRule | nr_reguły | sum | Rule | R0806T, R0808, S0804, ETH0606T, S0804-OLD, R0808-STM |
| RuleRemote | nr_reguły,slot,ID_celu,typ,dane… | sum | RuleOK | R0806T, R0808, S0804, ETH0606T, R0806T-OLD, S0804-OLD, R0808-STM |
| GetRuleRemote | nr_reguły,slot | sum | RuleRemote | R0806T, R0808, S0804, ETH0606T, S0804-OLD, R0808-STM |
| RulePWM | nr_reguły,akcja,procent,rampa_0.1s | sum | RuleOK | R0806T |
| GetRulePWM | nr_reguły | sum | RulePWM | R0806T |
| RuleTemp | nr_reguły,tryb,źródło,czujnik,kierunek,próg_0.1C,histereza_0.1C,okres_0.1s | sum | RuleOK | R0806T, R0808, R0808-STM |
| GetRuleTemp | nr_reguły | sum | RuleTemp | R0806T, R0808, R0808-STM |
| RuleFlags | nr_reguły,tryb_AND_OR,flaga1,stan1,flaga2,stan2,flaga3,stan3,akcje_flag_1…8 | sum | RuleOK | R0806T, R0808, S0804, ETH0606T, R0808-STM |
| GetRuleFlags | nr_reguły | sum | RuleFlags | R0806T, R0808, S0804, ETH0606T, R0808-STM |
| RuleTime | nr_reguły,tryb,zdarzenie,maska_dni,rok,miesiąc,dzień,godzina,minuta,sekunda,offset_min+720 | sum16 | RuleOK | R0808-STM |
| GetRuleTime | nr_reguły | sum | RuleTime | R0808-STM |
| RulePulse | nr_reguły,slot,ID_celu,wyjście,ticks_0.1s[,restart] | none | RuleOK | R0806T, R0808, S0804, ETH0606T, R0806T-OLD, S0804-OLD, R0808-STM |
| GetRulePulse | nr_reguły,slot | none | RulePulse | R0806T, R0808, S0804, ETH0606T, S0804-OLD, R0808-STM |
| PWM | akcja,procent[,rampa_0.1s] | sum | RuleOK | R0806T |
| GetPWM | brak | none | PWM | R0806T |
| StanRol | brak | none | R | S0804, S0804-OLD |
| RolAct | roleta,akcja,parametr (7: procent; 8/10: sekundy; inne: 0) | sum | RuleOK | S0804, S0804-OLD |
| RolTime | roleta,otwieranie_0.1s,zamykanie_0.1s | sum | RuleOK | S0804, S0804-OLD |
| GetRolTime | roleta | sum | RolTime | S0804, S0804-OLD |
| GetRolState | roleta | sum | RolState | S0804, S0804-OLD |
| RolTimed | roleta,kierunek_1_open_2_close,ticks_0.1s | sum | RuleOK | S0804 |
| KeyTime | wejście,krótko_0.1s,długo_0.1s | sum | RuleOK | R0806T, R0808, S0804, ETH0606T, R0806T-OLD, S0804-OLD, R0808-STM |
| GetKeyTime | wejście | sum | KeyTime | R0806T, R0808, S0804, ETH0606T, S0804-OLD, R0808-STM |
| SaveConfig | brak | sum | SaveOK | R0806T, R0808, S0804, ETH0606T, R0806T-OLD, S0804-OLD, R0808-STM |
| Defaults | brak | sum | RuleOK | R0806T, R0808, S0804, ETH0606T, R0806T-OLD, S0804-OLD, R0808-STM |
| SetFlag | flaga,akcja_0_nic_1_set_2_clear_3_toggle | sum | RuleOK | R0806T, R0808, S0804, ETH0606T, R0808-STM |
| GetFlags | brak | sum | Flags | R0806T, R0808, S0804, ETH0606T, R0808-STM |
| ReadTemp | czujnik | sum | T | R0806T od FW 40, R0808, ETH0606T od FW 38, R0808-STM, ETH-Mini-0404T |
| TempScan | brak | sum | RuleOK | R0808, R0808-STM |
| SetTemp | termostat,tryb,chłodzenie,źródło,czujnik,zadana_0.1C,histereza_0.1C,liczba_wyjść,[ID,typ,nr_wyjścia]… | sum | RuleOK | R0806T, R0808, R0808-STM |
| GetTemp | termostat | sum | THERM | R0806T, R0808, R0808-STM |
| GetTempCfg | termostat | sum | TEMP | R0806T, R0808, R0808-STM |
| NameGet | slot_etykiety | none | Name | R0806T, R0808, S0804, ETH0606T, R0806T-OLD, S0804-OLD, R0808-STM |
| NameSet | slot_etykiety,tekst_HEX | crc16 | NameOK | R0806T, R0808, S0804, ETH0606T, R0806T-OLD, S0804-OLD, R0808-STM |
| RTC | brak | none | RTC | R0808-STM |
| RTCEnable | 0 lub 1 | none | RTC | R0808-STM |
| RTCSet | sekundy_UNIX_UTC | none | RTCSetOK | R0808-STM |
| Board | brak | none | BOARD | R0808-STM |
| BoardNTC | beta (0 lub 2000–6000) | none | BoardNTC | R0808-STM |
| Astro | lokalizacja_aktywna,szerokość_e4+900000,długość_e4+1800000,UTC_min+720,EU_DST,0 | sum16 | RuleOK | R0808-STM |
| GetAstro | brak | sum | Astro | R0808-STM |

`none`: bez sumy; `sum`: suma liczb; `sum16`: suma modulo 65536; `crc16`: CRC16-CCITT tekstu pól. Szczegółowe ograniczenia wartości nadal sprawdza firmware; interfejsy encji i edytor reguł zapewniają dodatkową walidację. Tabela obejmuje komendy aplikacyjne, nie równoważne aliasy historyczne.

## Operacje w osobnej sesji

Search, Discovery, ModuleInfo, Chain, BOOT oraz Net/NetFind/NetSet/NetMAC/NetPorts/NetSave należą do adresowania, konfiguracji sieci i serwisu. Pozostają w obsłudze GRYFEXPERT (HA używa Discovery i Find podczas wykrywania). Nie są zwykłymi poleceniami adresowanymi z dowolnego makra. Flash przez most RTI nadal dotyczy R0806T, R0808 i S0804; pozostałe modele zachowują własne metody aktualizacji.

## Wdrożenie

1. Zainstaluj HA 0.3.16, uruchom HA ponownie i odśwież przeglądarkę.
2. W RTI Integration Designer użyj Driver Utilities → Update Driver dla GRYF 2.23, sprawdź modele i prześlij zapisany projekt do procesora.
3. Uruchom GRYFEXPERT 0.5.87 po zapisaniu bieżącego projektu. Odczytaj identyfikację modułów. Aktualizuj tylko moduły ze starszym firmware; nie zmieniaj samego numeru wersji w pliku projektu.
4. Na sprzęcie sprawdź reprezentatywne wyjścia, rolety, flagi i reguły między odległymi modułami. Testy programowe nie zastępują sprawdzenia okablowania ani rzeczywistych wersji urządzeń.
