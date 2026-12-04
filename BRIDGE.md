# Most GRYFEXPERT przez Home Assistant

## Konfiguracja modułów przez Home Assistant

Wymagane są integracja GRYFSMART 0.3.17 lub nowsza oraz GRYFEXPERT 0.5.94 lub nowszy.

1. Udostępnij adapter USB/RS-232 systemowi Home Assistant. W integracji GRYFSMART wybierz RS-232 i stałą ścieżkę `/dev/serial/by-id/...`. Parametry portu to 115200 bit/s, 8N1, bez kontroli przepływu. Most może też używać istniejącego połączenia integracji z ETH0606T lub ETH-Mini-GATE.
2. Otwórz **Ustawienia → Urządzenia i usługi → GRYFSMART → Konfiguruj → GRYFEXPERT — most serwisowy**. Włącz most, wybierz wolny port TCP, domyślnie **4212**, identyfikator, domyślnie **HA-1**, i klucz parowania złożony z 32 znaków hex. Zachowaj wygenerowany losowy klucz. Każda instancja integracji wymaga własnego portu.
3. W GRYFEXPERT wybierz **Home Assistant**. Podaj adres komputera HA, np. `homeassistant.local`, port mostu, identyczny identyfikator oraz klucz. Port 4212 jest oddzielny od portu panelu HA 8123. Jeżeli HA działa w kontenerze, udostępnij również port mostu w konfiguracji sieci kontenera.
4. Wybierz **Połącz**, następnie rozpoznaj moduły i odczytaj konfigurację. Dostępne są polecenia aplikacji, w tym konfiguracja reguł, nazwy i zapis konfiguracji. Zapis EEPROM następuje dopiero po użyciu odpowiedniego polecenia zapisu w GRYFEXPERT.
5. Zapisz projekt i wybierz **Rozłącz**. HA ponownie otworzy połączenie, sprawdzi tożsamość modułu i odczyta nazwy oraz stany. Po zmianie adresów lub składu sieci wykonaj ponowne wykrywanie w HA.

Podczas sesji tylko GRYFEXPERT korzysta z komunikacji. HA wstrzymuje odpytywanie, a próba sterowania z HA zwraca błąd sesji serwisowej. Takie komendy nie są odkładane do późniejszego wykonania. Encje modułów są tymczasowo niedostępne. Czujnik diagnostyczny **GRYFEXPERT — sesja serwisowa** pokazuje `disabled`, `ready` lub `active`. Drugi klient otrzymuje odmowę. Utrata połączenia lub brak heartbeat przez 8 sekund kończy sesję i przywraca odczyty HA. Wyładowanie integracji i zatrzymanie HA zamykają sesję oraz serwer mostu.

Most udostępnia konfigurację aplikacji. Zapis Flash, komendy BOOT, CHAIN i FLASH są blokowane. Pierwsza instalacja bootloadera wymaga ISP/USBasp. Do obsługi aktualizacji użyj obsługiwanego połączenia COM, ETH lub RTI.

Most TCP przesyła klucz i komendy bez szyfrowania. Korzystaj z zaufanej sieci lokalnej lub VPN, bez przekierowania portu do Internetu. Zmiana klucza lub wyłączenie mostu w opcjach przeładowuje integrację i kończy dotychczasową sesję.

Aktualizacja istniejącej integracji zachowuje jej identyfikatory encji. Przy zastępowaniu starszego, odrębnego sterownika wykonaj kopię zapasową HA i zaplanuj mapowanie encji, zwłaszcza istniejących `light.*` na wyjścia `switch.*`. Instalacja mostu sama nie migruje pulpitu ani automatyzacji. Testy wykonano na symulatorach komunikacji. Odbiór fizycznego adaptera i modułów wymaga testu instalacyjnego.

