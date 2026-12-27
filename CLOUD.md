# Projekty chmury GRYFSMART w Home Assistant

Integracja 0.3.19 udostępnia projekty z tej samej chmury, z której korzysta GRYFEXPERT. W panelu **GRYFEXPERT** w HA można wybrać projekt i jego wersję, zaimportować nazwy i pomieszczenia oraz edytować reguły projektu i zapisać jego nową wersję w chmurze. Dane logowania HA i chmury są oddzielne.

## Logowanie i wybór projektu

1. Zaloguj się do HA jako administrator. Otwórz **GRYFEXPERT → Nazwy z projektu i nazwy regulatorów → Projekt z chmury GRYFSMART**.
2. Wpisz **Login lub e-mail chmury** i **Hasło chmury GRYFSMART**, a następnie wybierz **Zaloguj do chmury**. Użyj tego samego konta co w programie GRYFEXPERT.
3. Wybierz **Pobierz listę projektów**, a potem **Projekt w chmurze**. **Pokaż kolejne projekty** pobiera następną część listy.
4. Wybierz **Wersja projektu**; możesz pobrać także historyczne wersje przez **Pokaż starsze wersje**. Następnie kliknij **Pobierz podgląd**.

Logowanie Google OAuth nie jest obsługiwane w panelu HA. Użyj konta tej samej chmury, do którego możesz zalogować się loginem lub e-mailem i hasłem.

## GRYF360 w Home Assistant od wersji 0.3.24

1. Po aktualizacji integracji przez HACS uruchom Home Assistant ponownie i odśwież panel. Jako administrator otwórz **GRYFEXPERT**. W sekcji **GRYF360** przy właściwym połączeniu kliknij **Wybierz projekt w chmurze**.
2. Zaloguj się do chmury GRYFSMART kontem właściciela projektu. Wybierz **Pobierz listę projektów**, wskaż inwestycję i otwórz **Pobierz podgląd** najnowszej wersji. Sprawdź nazwę instalacji i wszystkie moduły.
3. Dla nowego projektu kliknij **Włącz monitoring** i potwierdź. Jeżeli klucz dla tej inwestycji już powstał w aplikacji, wybierz **Mam już klucz**, wklej go i kliknij **Połącz z kluczem**. Nie trzeba edytować plików YAML ani restartować HA po powiązaniu.
4. Sprawdź czas potwierdzonego raportu i pełnego skanu. W [GRYF360](https://retusz.home.pl/gryf360/app/) zaloguj się na to samo konto. Na telefonie w **Konto** włącz powiadomienia i wybierz **Wyślij test**.

Monitoring jest dobrowolny. Po włączeniu Home Assistant przekazuje do GRYF360 stan połączenia, ID, modele, wersje firmware, dostępność oraz dostępne liczniki restartów. Po wylogowaniu z chmury raportowanie działa dalej. Wybierz **Wstrzymaj monitoring**, aby je zatrzymać.

### Obsługa i odzyskiwanie

- Jeden wpis GRYFSMART obsługuje jedną inwestycję. Przed włączeniem panel sprawdza aktualny projekt z chmury i pełną zgodność ID oraz modeli 1–35 modułów. Dwa projekty o identycznym sprzęcie rozróżnia ich identyfikator w chmurze. Sprawdź wybór przed potwierdzeniem.
- Po utracie połączenia otwórz podgląd tego samego projektu i ponów parowanie. HA zachowuje klucz niepotwierdzonej próby. Inny projekt dostanie własny klucz.
- Klucz raportowania trafia do prywatnego magazynu Home Assistant na dysku. Chroń dostęp do hosta i kopii zapasowych. Plik projektu nie przenosi tego klucza. Usunięcie wpisu GRYFSMART wstrzymuje wysyłkę. HA zachowuje lokalne powiązanie do ponownego użycia po uwierzytelnieniu właściciela i potwierdzeniu projektu. Utrata danych HA bez kopii klucza wymaga pomocy administratora GRYF360.
- Po rozbudowie odśwież wykryte moduły w HA i zapisz najnowszą wersję projektu w chmurze. Wstrzymaj monitoring, pobierz aktualny podgląd i kliknij **Zaktualizuj listę modułów i wznów**. Zwykłe wznowienie zachowuje starą listę.
- Pełny skan zwykle odbywa się co minutę, zgłoszenie stanu połączenia co 30 sekund. Podczas serwisu i przy niepełnych danych HA pomija skan. Dwa pełne skany bez odpowiedzi powodują alarm w GRYF360. Powiadomienia w telefonie wymagają oddzielnej zgody i aktywnej sesji w aplikacji.
- Wykrycie wcześniejszego pilotażu GRYF360 pozostawia dotychczasową wysyłkę i lokalne automatyzacje bez zmian, blokując drugiego nadawcę. Dla nowych instalacji wystarcza integracja GRYFSMART.

## Nazwy i pomieszczenia w HA

Podgląd pozwala sprawdzić projekt, jego wersję, modele i ID modułów oraz liczbę nazw i pomieszczeń. Import wymaga zgodności ID i modeli z wybraną instalacją HA. Wybierz **Importuj nazwy i pomieszczenia do HA** dopiero po sprawdzeniu podglądu.

Import zapisuje etykiety i grupy w lokalnych ustawieniach integracji HA. Samo otwarcie projektu, podgląd i import nazw nie zapisują reguł ani parametrów do sterowników. Etykiety modułów i kanałów pochodzące z projektu mogą mieć w HA do **100 znaków**. Nazwy zapisywane do EEPROM modułu nadal mają limit **18 znaków**; długi opis projektu nie rozszerza pamięci urządzenia.

## Reguły projektu i nowa wersja w chmurze

Po wybraniu projektu otwórz edytor jego reguł, wybierz moduł i pozycję reguły, a następnie odczytaj konfigurację. Możesz zmienić regułę albo dodać ją w wolnej pozycji. Projekt GRYFEXPERT ma 16 pozycji reguł na moduł; nowa reguła zaczyna jako wyłączona. Dostępne warunki i akcje zależą od modelu modułu. Przed zapisem sprawdź nazwę reguły, zdarzenia, warunki i akcje.

Reguły edytuj na bieżącej wersji projektu. Historyczne wersje służą do podglądu i importu nazw; zapis oparty na starszej rewizji jest odrzucany. Podgląd i szkic edycji wygasają po 10 minutach, również wtedy, gdy sama sesja logowania jest jeszcze ważna.

Formularz HA udostępnia obsługiwaną część konfiguracji reguły. Dodatkowe pola projektu, np. wybór programu GRYF BASIC, są zachowywane przy edycji istniejącej reguły i nie są zerowane. Reguły z warunkami lub danymi nieobsługiwanymi przez aktualny edytor mogą zostać odrzucone; edytuj je w pełnym GRYFEXPERT. Pozostałe moduły, reguły, programy, ustawienia połączenia i zapisany punkt odniesienia projektu pozostają zachowane.

Jawne zapisanie projektu do chmury tworzy **nową wersję** tego samego projektu. Nie zastępuje historii ani nie uruchamia zapisanych reguł w fizycznym module. Import nazw do HA, zapis wersji w chmurze i zapis konfiguracji do sterownika są osobnymi operacjami. Zmiany w chmurze będą widoczne po ponownym pobraniu projektu także w GRYFEXPERT.

Przy zapisie HA przekazuje rewizję projektu, na której oparto edycję. Jeśli ktoś zapisał nowszą wersję w GRYFEXPERT albo innej sesji, chmura odrzuci zapis z konfliktem. Pobierz aktualny projekt, sprawdź zmiany i ponów edycję. Nie ma automatycznego nadpisywania nowszej wersji ani automatycznego scalania reguł.

Jeśli wynik zapisu jest niepewny po zerwaniu połączenia, ponów **ten sam przygotowany zapis**. Identyfikator żądania i przygotowany projekt pozostają takie same, aby serwer rozpoznał powtórzenie i nie tworzył dodatkowej wersji. Niepewnego zapisu nie traktuj jako zakończonego, dopóki panel nie potwierdzi wyniku. Po wygaśnięciu sesji lub restarcie HA zaloguj się ponownie i sprawdź najnowsze wersje projektu przed kolejną edycją.

## Sesja i połączenie

Hasło trafia do backendu HA tylko podczas logowania, a następnie przez HTTPS do istniejącego API chmury. Token i przygotowane dane sesji są przechowywane wyłącznie w pamięci backendu, przypisane do zalogowanego administratora HA. Sesja trwa do **15 minut**, może wygasnąć wcześniej po stronie chmury i znika po restarcie HA. Nie jest zapisywana w konfiguracji integracji ani w przeglądarce. Wybranie **Wyloguj z chmury** usuwa lokalną sesję; ponowne użycie chmury wymaga logowania.

HA komunikuje się ze stałym endpointem `https://retusz.home.pl/CLOUD-GRYFEXPERT/API/index.php`. Nie trzeba podawać alternatywnego adresu serwera ani otwierać portu mostu TCP GRYFEXPERT. Dostęp HTTPS z HA do tego serwera jest wymagany do logowania, pobierania projektów i zapisu nowej wersji. Problemy z kontem lub chmurą nie zmieniają zapisanych lokalnie nazw w HA ani konfiguracji modułów.
