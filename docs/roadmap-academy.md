# Academy · roadmapa zdalnego szkolenia polskiego czatu

15.12.2026 · Aktualny zakres PR 3A–4C. [Plan kampanii i kryteria jakości](polski-czat-kampania-zdalna.md).

## Cel i wynik

**Academy działa w ograniczonym czasie i budżecie.** Rozwijamy polski czat na gotowych modelach. Budowa modelu od podstaw oraz strojenie reguł pod pojedyncze przykłady są poza zakresem. Priorytet ma mierzalna poprawa na całej klasie rozmów przy możliwie niskim koszcie wykonania i utrzymania.

Przed rozpoczęciem etapu ustalamy, jakie zachowanie poprawiamy, na jakich nowych rodzinach je sprawdzimy i kiedy kończymy pracę. Po osiągnięciu wymaganego wyniku przechodzimy dalej. Jeżeli przyrost nie uzasadnia kolejnych nakładów, zachowujemy dotychczasowy model. Progi jakości i blokady błędów krytycznych pozostają w mocy.

Jedna zatwierdzona kampania ma jeden limit kosztu i czasu. Academy wynajmuje VM na zadanie, pobiera jeden zestaw wag, rozstrzyga potrzebę treningu, odbiera artefakty i niszczy VM. Dalsza ocena działa na kontrolerze. Brak luki oznacza zachowanie rodzica. Utrata dowodu oznacza wynik nierozstrzygnięty. Żadna z tych sytuacji nie uprawnia do nowego najmu.

Poprzednia kampania zakończyła się po czterech usuniętych VM z wynikiem 0/24 odpowiedzi i wstępnym kosztem 0,440 USD. To diagnoza przygotowania środowiska. Wciąż nie wiadomo, czy baza NF4 ma lukę. Nie wznawiać zakończonych przydziałów ani nie składać kampanii z osobnego zlecenia pomiaru i dwóch najmów na trening.

## Podział implementacji i odbiór

Poniższe pakiety opisują zmiany w katalogu roboczym i ich odbiór na zaślepkach. Numeracja nie oznacza opublikowanych pull requestów.

| PR | Odpowiedzialność i implementacja | Warunek odbioru offline |
|---|---|---|
| 3A | Izolacja testów w `tests/conftest.py`. Osobny proces pytest w Linuksie, usuwanie poświadczeń, blokada sieci IP przez seccomp również w procesach potomnych, blokada klientów usług. | Zaślepki Vast, SSH, modelu i recenzentów. Brak filtra zatrzymuje sesję przed importem testów. |
| 3B | Kontrakt `campaign_v1` w `remote_gemma.py`. Weryfikacja dwóch paczek, odrębnych identyfikatorów przebiegów, rewizji, manifestu wag i budżetu w `gemma_vast_executor.py`. | Jeden limit VM plus dwie rezerwy na recenzje. Zmienione pliki lub przekroczony łączny transfer blokują utworzenie VM. |
| 3C | Jeden przydział, wspólny termin i timer systemd użytkownika na kontrolerze. Sprawdzenie przedpłaty bez automatycznych doładowań. | Utrata odpowiedzi po utworzeniu VM prowadzi do odczytu dziennika. Jeden identyfikator VM dla całej kampanii. Brak drugiego create po restarcie. |
| 3D | Nadzór w `gemma_supervision.py`. Stan, czas, historia, sygnał co 5 s w trakcie pracy, pauza, wznowienie, naprawa i stop. | Naprawa dotyczy konkretnego etapu i zgłoszonego błędu. Polecenie z wcześniejszego wywołania nie wystarcza. Przekroczenie terminu zachowuje rezerwę na zamknięcie. |
| 3E | Transfer w `gemma_vast_local.py` i `gemma_bootstrap.sh`. Najpierw zależności i test zapisu oraz odczytu w sandboxie, potem wagi. Weryfikacja SHA-256, wznowienie części oraz liczniki. | Gotowe pliki pozostają na tej VM. Przerwane pobranie zachowuje postęp. Blokada ponownego pełnego pobrania dużego uszkodzonego pliku. Zestawienie transferu po ponownym połączeniu. |
| 3F | `gemma_vast_baseline.py` i `gemma_vast_campaign.py`. Pomiar NF4, warunkowa kontrola, kandydat, odbiór i sprawdzenie wyników. | Historycznie liczono różne finały. Od 4A w pomiarze 8 × 3 wymagamy potwierdzenia zaplanowanej kompetencji w dwóch rodzinach. Brak luki i ucięcie blokują trening. Restart po kontroli nie powtarza ramienia. |
| 3G | Zamknięcie, rozliczenie i ocena trzech wariantów. Dwie opinie, decyzja i raport. | Po odebraniu wymaganych dowodów VM zostaje usunięta przed recenzjami. Błąd lub stop prowadzi do sprzątania. Brak potwierdzenia kosztu pozostaje jawny. Bez automatycznej aktywacji. |

Praca była rozdzielona między izolację testów, nadzór i transfer. Integracja kontrolera łączy te zakresy, sprawdza odzyskiwanie i rozgałęzienia NF4. Weryfikacja objęła 206 testów w ośmiu plikach. Nie potwierdza czasu GPU, jakości odpowiedzi ani faktury.

## Kiedy szkolić zdalnie

Trening lokalny oraz lokalne wznowienie z checkpointu pozostają dostępne w Academy. Miejsce wykonania wybiera operator. Zdalny GPU jest preferowany dla zatwierdzonych kampanii, gdy daje przewagę i ponad połowę płatnego czasu VM można przeznaczyć na pomiar NF4, trening i generację. Przerwanie kampanii zdalnej pozostawia decyzję o wykonaniu lokalnym operatorowi.

1. Przed najmem przygotować dane, paczki i rewizję kodu. W planie czasu uwzględnić start VM, gotowość obrazu, pobranie i weryfikację wag, pracę modelu, odbiór oraz zamknięcie. Użyć pomiaru porównywalnego profilu, jeśli jest dostępny. Szacunek bez pomiaru oznaczyć jako prognozę. Jeżeli narzut ma pochłonąć co najmniej połowę płatnego okna lub zabraknie czasu na pełną pracę i zamknięcie, skrócić przygotowanie albo wybrać wykonanie lokalne.
2. Na VM użyć gotowego, przypiętego środowiska tam, gdzie jest dostępne. W ramach jednego najmu zweryfikować jeden zestaw wag, użyć go do NF4, kontroli i kandydata oraz odebrać wyniki. Wyznaczyć najpóźniejszy start pracy modelu z rezerwą na odbiór i zamknięcie. Po przekroczeniu tej granicy zapisać powód i zakończyć najem. Brak luki prawidłowo kończy kampanię po sondzie.
3. Sprawdzić warunek wykorzystania płatnego czasu w raporcie po rzeczywistej kampanii. Zestawić płatny czas VM z czasem pomiaru, treningu i generacji oraz osobno pokazać przygotowanie, transfer i weryfikację wag, odzyskiwanie, odbiór i zamknięcie. Nakładające się odcinki pracy modelu liczyć raz. Recenzje po zwolnieniu VM raportować osobno. Przy niepełnym pomiarze pozostawić udział pracy modelu jako nieznany. Do implementacji pozostaje obliczanie tych czasów z dziennika nadzoru i dowodów wykonania. Decyzje o starcie i przerwaniu DEV96 sprawdzono na zaślepkach.

### Automatyczny wybór przed zleceniem

Planer Gemmy wylicza czasy i koszt etapów z przypiętych metadanych paczek i założeń runtime. Porównuje lokalny host z Vast, w tym koszt dwóch recenzji po zwolnieniu VM. Warunek Vast obejmuje pełną rezerwę pieniężną i czasową najmu, większość płatnego czasu na pracę modelu oraz szybsze zakończenie, jeśli oba hosty się kwalifikują. Remis wygrywa lokalny host. Jeżeli kwalifikacji brak, planer zapisuje wybór scenariuszowy i wstrzymuje wybór wykonawczy. Wybór nie stanowi zgody na start. Lokalny runner i kontroler Vast przyjmują zlecenia przez istniejące ścieżki.

~~~bash
PYTHONPATH="$PWD/modules/venom-module-academy:$PWD" .venv/bin/python -m venom_module_academy.training.scripts.academy.gemma_program \
  --execution-plan KATALOG_PILOTA --estimates zalozenia.json --output plan.json
~~~

Podaj źródło kosztów i czasów. Ustaw kwalifikację po potwierdzeniu zgodności GPU, runtime, tej samej bazy i checkpointu oraz porównywalnego pomiaru pracy i transferu. Dla Vast stawka i koszty transmisji muszą pochodzić z ważnej wyceny oferty. Odczyt źródeł i tworzenie raportu są lokalne. Powtórzenie z innymi założeniami wymaga nowej ścieżki raportu.

## Dane i transfer

Dla manifestu `pl-redakcja-nf4-20261215` siedem plików zajmuje 23 951 734 406 B. Trzy pełne pobrania wymagałyby 71 855 203 218 B. Wspólna kopia ogranicza ten składnik o 47 903 468 812 B, czyli 66,7%. To porównanie teoretyczne. NF4 w tym przebiegu jest stosowane po pobraniu wag. Kontroler przekazuje manifest, a VM pobiera pliki ze źródła. Nie utrzymujemy dysku ani hosta między kampaniami.

- Przed najmem `transfer-plan.json` zapisuje rozmiary wag, obu archiwów i plików startowych. Profil ma pomieścić także narzut zależności i odbioru. Oszacowanie plików nie zastępuje limitu całej usługi.
- `<plan_id>.log` zawiera zdarzenia JSONL, czas, postęp pobrania, ponowne użycie i rozmiar planowanej wysyłki. `report.json` rozdziela `transfer_plan` i `transfer_observed`. Licznik z pobrania to przyrost plików zaobserwowany w logu. Ponowne połączenie może wymagać ponownego przesłania paczki startowej.
- Brak poprawnego logu daje `null`. Nagłówki, ruch zależności, retransmisje, wyniki i ruch po ostatnim sygnale mogą nie wejść do licznika. Rozliczenie pochodzi od dostawcy. Nie wyliczać faktury z rozmiaru plików.
- Academy porównuje dostępne oferty według prognozowanego kosztu całej kampanii. W wycenie skraca wyłącznie czas pobrania wag względem minimalnej przepustowości profilu. Resztę czasu i opłatę za transfer liczy bez zmian. Oferta musi mieścić się w pełnym limicie godzinowym, całkowitym i kredytowym jeszcze przed tym porównaniem. `quote-*.json` zapisuje wynik szacunku. Prędkość z oferty to deklaracja dostawcy. Faktyczny czas pobrania zależy też od źródła i zapisu na VM.

## Obsługa i naprawy

W katalogu wejść `gemma-remote/<id>` umieścić parę, DEV, rubrykę, kwalifikację, archiwa oraz `weights.json`. Katalog `staging/` zawiera dokładny zestaw z `STAGING_FILES`. Pole `vast.staging_sha256` to `fingerprint` mapy nazw na SHA-256 ośmiu plików. Skrypt musi odpowiadać bieżącej wersji modułu. Dla nowego wydania przygotować świeże paczki, rewizję i zgodę na skrót nowego planu. Dawny katalog `adaptive-staging` nie stanowi gotowego wydania.

Przy braku wcześniejszego dowodu ustawić `baseline_training_gate_met=false` i przypiąć `vast.probe_sha256` do manifestu z `nf4/` zawierającego `campaign.json`, `dev.json`, `vast-profile.json` i taki sam `weights.json`. Wymagane są osobne dopuszczenie automatycznego startu oraz zatwierdzenie planu. Wcześniejszy potwierdzony pomiar pozwala pominąć sondę. Nie wykorzystywać historycznego trybu samodzielnej sondy do automatycznej kampanii.

Stan kontrolera w `state.json` obejmuje także oczekiwanie na VM, sprzątanie, recenzje i rozliczenie. Szczegóły pracy zdalnej trafiają do `supervision.json` oraz `supervision/`. Z katalogu Venoma z zainstalowanym modułem można odczytać bieżący stan po rozpoczęciu nadzoru. Zmienna ROOT wskazuje katalog wykonania z plikiem stanu.

```bash
.venv/bin/python -m venom_module_academy.services.training_experiments.gemma_supervision "$ROOT" status
```

- `pause` zatrzymuje wejście do kolejnego nadzorowanego etapu. `resume` zwalnia pauzę. `stop` zgłasza przerwanie. Trwająca operacja może zakończyć się dopiero w punkcie kontroli. Sygnał życia procesu nie świadczy o postępie GPU.
- `repair` działa w stanie `awaiting_repair`. Po diagnozie dozwolony jest jeden powrót na etap, z kontrolą tożsamości hosta i zapisanych zamiarów. Nie powtarzać niewiadomego startu treningu. Dla generacji z zapisanym żądaniem odzyskiwać odpowiedź. Nie zmieniać danych ani kryteriów jakości podczas naprawy.
- Okno `vast.intervention_seconds` domyślnie trwa 60 s, maksymalnie 300 s. Zero wyłącza oczekiwanie. Pauza ani naprawa nie przesuwają terminu najmu. Podczas oczekiwania VM pozostaje płatna. Timer przeżywa utratę procesu kontrolera, wymaga działającego WSL i łączności z Vast.
- Sprawdzić `cleanup` oraz `billing` w raporcie. Niepotwierdzone zamknięcie wymaga uzgodnienia tego przydziału. Koszt wstępny lub oczekujący nie zwalnia budżetu na nowe zadanie.

## Dalsza kolejność

**PR 4A–4C · [Doszkalanie kompetencji językowych](kompetencje-jezykowe-pl.md).** Implementacja w katalogu roboczym Academy, bez publikacji PR i uruchomienia kampanii.

| Pakiet | Co działa offline | Co jest potrzebne przed kampanią |
|---|---|---|
| 4A | Ocena każdej tury według kryteriów, źródło błędu i liczba niezależnych rodzin. Wspólny najem odrzuca starą regułę dwóch różnych finałów. | Oznaczone kryteria, zweryfikowany kontekst i identyfikatory rodzin. |
| 4B | Wybór zatwierdzonych przykładów dla dominującej luki, kontrola i kandydat, wspólne przykłady ochronne i walidacja. | Archiwum z metadanymi, rozłączny DEV, kodowanie i sprawdzenie ekspozycji. |
| 4C | Przyrost względem bazy i kontroli, transfer, regresje, koszt i decyzja ograniczona bramkami produktu. | Próg przyrostu, budżet oraz rzeczywiste odpowiedzi i rozliczenie. |

1. Utrzymać izolowaną regresję z awariami wstrzykiwanymi w trakcie symulacji. Uruchamiać pytest dla modułu oddzielnie z `--import-mode=importlib` i `ENV_FILE=/dev/null`. Izolacja IP nie obejmuje odziedziczonych połączeń ani lokalnych gniazd Unix. Nie podłączać usług przez lokalne proxy.
2. Przygotować wersjonowany pakiet kampanii przed osobno zatwierdzonym zadaniem operacyjnym. Nie używać płatnej usługi jako testu E2E. Pomiar i ewentualny pilot pozostają niewykonane.
3. Po uzyskaniu dowodów ocenić korekty, retencję, krytyczne błędy i zgodność recenzentów na rozłącznych rodzinach. Dalej pozostają dobór kolejnych danych, DEV96, potwierdzenie i panel Studio. FINAL48 pozostaje zamknięty.

## Przekazanie po 4C · 15.12.2026

Academy `main`, baza `21ddbef`, zmiany robocze wcześniejszych etapów oraz 4A–4C. Odbiór offline obejmuje 244 zaliczone testy w 10 plikach modułu, jedno ostrzeżenie o przestarzałym aliasie AnyIO w Starlette. Sprawdzono także rozgałęzienia NF4, restart kontrolera, nadzór, transfer, oceny i sprzątanie. Ruff oraz `git diff --check` przeszły. Bramka hosta `make pr-fast` wybrała frontend. Pokrycie zmienionych linii Academy w tej bramce jest niedostępne.

W tej pracy nie utworzono zasobów, koszt usług wynosi 0 USD. Brak wyniku jakościowego NF4. Następny krok to inwentaryzacja istniejących zapisów i zatwierdzonego archiwum, przypisanie kryteriów oraz przygotowanie artefaktów wejściowych. Gdy dowody nie potwierdzają jednej klasy błędu, nie tworzyć fikcyjnej diagnozy dla generatora danych. Nie uruchamiać płatnego testu.

## Dane pilota po 4C · 15.12.2026

Przygotowano [pakiet odmiany miejsca po korekcie](../../../data/training/gemma-remote/pl-odmiana-miejsca-20261215/README.md) na podstawie dwóch surowych zapisów i dopuszczonego archiwum. Zawiera zakodowane ramiona po 36 rekordów treningowych, wspólną walidację, rozłączny DEV 8 × 3, manifest sondy oraz rubrykę. Różnica ekspozycji to 3,57% przy dopuszczalnych 5%. Obie paczki treningowe mają łącznie 809 499 B. [Raport offline](../../../data/training/gemma-remote/pl-odmiana-miejsca-20261215/preflight.json) dokumentuje rozłączność i trzy rozgałęzienia bramki potwierdzenia luki.

Przed zadaniem wykonawczym pozostają przypięcie wersji Academy i kwalifikacja recenzenta dla rubryki tego pilota. W ramach jednego dopuszczonego najmu świeży pomiar NF4 powinien najpierw sprawdzić, czy klasa błędu występuje nadal. Dotychczasowy koszt tego etapu wynosi 0 USD. FINAL48 jest zamknięty.

## DEV96 · odbiór offline · 15.12.2026

[Szersza para Gemmy 12B](../../../data/training/gemma-remote/pl-odpowiedz-dev96-20261215/README.md) obejmuje po 48 rekordów i 16 rodzin na ramię. Kandydat łączy korekty, retencję, fleksję i wierność gotowej wiadomości. Dane i ekspozycję zamrożono przed pomiarem. Obie paczki zajmują łącznie około 1,09 MB. Różnica nadzorowanych tokenów wynosi 3,11%.

Kontroler Academy ma wspólną bramkę dla 32 rodzin DEV96 i krótką, rozłączną sondę dla dodatkowych ośmiu rodzin. W [odbiorze na zaślepkach](../../../data/training/gemma-remote/pl-odpowiedz-dev96-20261215/preflight.json) poprawa w dwóch nowych rodzinach wystarczyła do przejścia do potwierdzenia. Brak luki i każda z czterech regresji zatrzymały kandydata.

[Kalibracja recenzenta i plan jednego najmu](../../../data/training/gemma-remote/pl-odpowiedz-dev96-20261215/README.md#kwalifikacja-recenzenta) przeszły odbiór na zaślepkach. Kalibracja ma osiem rozłącznych rodzin i 72 oceny tur. Academy wymaga zgodności każdej oceny oraz zapisu pokwitowań dla dokładnej rubryki DEV96.

Pełna ścieżka liczy 24 odpowiedzi sondy, 48 aktualizacji na ramię, 288 odpowiedzi porównawczych, odbiór, możliwość interwencji, zamknięcie i dwie recenzje. Archiwalny scenariusz potrzebuje od 81:35 do 91:10 przy limicie 60 minut. Szybszy scenariusz na zaślepce mieści się w 57:59 i 0,563662 USD. Rezerwacje wszystkich żądań jednej recenzji są wyższe od jej limitu 0,025 USD, więc ukończenie rzeczywistej recenzji zależy od rozliczenia żądań.

[Rzeczywista kwalifikacja i symulacja RTX 5090](../../../data/training/gemma-remote/pl-odpowiedz-dev96-20261215/dev96-readiness.json) z 15.12.2026. Pierwsza kwalifikacja zakończyła się odrzuceniem recenzenta przy zgodności 63/72 i koszcie 0,002592775 USD. Przygotowano drugi ślepy pakiet z kryteriami tur zgodnymi z formatem DEV96. Historyczny niewykorzystany limit wynosi 0,009407225 USD. Do ponownej kwalifikacji wracamy przed treningiem. Do czasu potwierdzenia wszystkich ocen i flag krytycznych brak dopuszczenia.

[Przy jednym najmie i dwóch pełnych recenzjach](../../../data/training/gemma-remote/pl-odpowiedz-dev96-20261215/README.md#profil-rtx-5090-i-obie-recenzje) symulacja przy 500 Mb/s, 3 s/turę i 8 s/aktualizację zajmuje 57:59. Rezerwacja wynosi 0,715067 USD. Wariant 4 s/turę przekracza godzinę. Przed wykonaniem pozostają przypięcie rewizji, odświeżenie wyceny i potwierdzenie wydajności. Bez najmu, treningu i otwierania FINAL48.

## DEV96 · kontrola czasu przed rozpoczęciem etapu

[Raport na zaślepkach](../../../data/training/gemma-remote/pl-odpowiedz-dev96-20261215/dev96-windows-offline.json) obejmuje pięć etapów i 15 prób granicznych. Academy `main`, baza `21ddbef`, zmiany robocze. Koszt tego etapu 0 USD. Nie utworzono zasobów. Testy Vast i OpenRouter korzystają wyłącznie z zaślepek. Rzeczywista kwalifikacja recenzenta pozostaje do wykonania przed właściwą kampanią treningową, przed najmem. Pierwsze odrzucenie pozostaje w mocy.

Dla DEV96 umieść założenia planera w `campaign.json` pod `vast.execution_estimates`. Kontroler przelicza je z przypiętych danych pary, sondy i pakietów przed dopuszczeniem zlecenia. Wymaga wyboru Vast, zgodnych limitów i potwierdzonych parametrów. Scenariusz RTX 5090 pozostaje symulacją z `qualified=false`. Raport nie daje zgody na start.

| Etap | Najpóźniejszy start od wyznaczenia terminu najmu | Wymagana pozostała liczba sekund |
|---|---:|---:|
| Sonda NF4 | 15:56 | 2284 |
| Trening kontroli | 17:08 | 2212 |
| Generacja bazy i kontroli | 23:32 | 1828 |
| Trening kandydata | 33:08 | 1252 |
| Generacja kandydata | 39:32 | 868 |

Wartości dla 54 min VM przy 3 s na turę i 8 s na aktualizację. Zachowujemy 180 s na odbiór, 340 s na zamknięcie i konserwatywnie pełne 60 s interwencji na każdym sprawdzeniu. Dwie recenzje po 180 s mieszczą się poza czasem VM. Nadzorca porównuje zegar z terminem po pauzie i przed uruchomieniem pracy. Po restarcie istniejący zamiar wykonania kieruje do dotychczasowej procedury odzyskania. Nie zwiększa to terminu najmu. Spóźnienie nowej pracy zapisuje `window-stop.json` oraz `window_stop` w raporcie, z etapem i brakującym czasem. Kontroler pomija recenzje i sprawdza, czy może bezpiecznie zamknąć przydział.

### Ochrona wyników przed usunięciem VM

Kontroler, lokalny timer i polecenie `--cleanup-only` muszą poczekać na zwolnienie blokady odbioru. Zapis zamiaru uruchomienia wystarcza do ochrony pracy nawet po utracie odpowiedzi SSH. Przed zamknięciem sprawdzamy zakończenie każdej rozpoczętej próby, zgodność identyfikatora, potwierdzenie checkpointu i sumy lokalnych archiwów oraz rozpoczętych generacji. Sprawdzamy oba ramiona i sondę. Po zatwierdzeniu zamknięcia trwały zapis blokuje kolejny start.

Przy `campaign_gemma_collection_active` trwa praca. Przy `campaign_gemma_preservation_required` sprawdź zakres w `preservation-pending.json`, stan tej samej próby i możliwość odzyskania danych na tym samym hoście. Po odtworzeniu i weryfikacji dowodów kolejny krok kontrolera ponowi kontrolę. Nie usuwaj znaczników ani nie powtarzaj startu. Sam STOP, brak SSH lub upływ rezerwy nie potwierdza nieodwracalnej awarii. Tylko operator może rozstrzygnąć wyjątek po udokumentowaniu utraty sterowania i braku możliwości naprawy dla konkretnej VM.

Okna startu i limit kampanii pozostają bez zmian. Gdy odzyskanie danych zagraża limitowi, konieczna jest natychmiastowa interwencja operatora. Utrzymanie VM może nadal generować opłaty. Academy nie gwarantuje zachowania danych po odcięciu usługi przez dostawcę.

Odbiór obejmuje 69 testów kontrolera i planera, w tym spóźnioną sondę i oba treningi po restarcie. Rozliczenie czasu opisano poniżej.

### Rozliczenie najmu i wybór kolejnej oferty

Wdrożenie lokalne, odbiór wyłącznie na zaślepkach. W `report.json` pole `lease_accounting` obejmuje czas od zgłoszenia najmu do potwierdzonego zamknięcia. To przybliżenie okresu naliczania opłat. Dwie recenzje poza VM pozostają w rozliczeniu całej kampanii. Plan DEV96 zapisuje prognozę `lease_forecast` przed wyborem oferty.

- Dziennik nadzoru wyznacza czasy etapów, napraw i pauz. Brak przypisania trafia do `unattributed`. Nakładające się odcinki są liczone raz i oznaczane jako niespójne.
- Praca modelu obejmuje wszystkie segmenty właściwego treningu z archiwów obu ramion oraz generowanie dialogów NF4 i DEV wraz z tokenizacją i dekodowaniem. To czas operacji modelu, a nie odczyt zajętości układów GPU. Ładowanie, próby techniczne, transfer i odbiór należą do narzutu. Warunek efektywności to ponad 50% czasu VM.
- Kwota Vast ma status wstępny. Alokacja według czasu obejmuje również opłaty transferowe. Podział na pracę modelu i narzut oraz podział na etapy opisują tę samą kwotę. Nie sumować obu podziałów. Niepełny rachunek nie daje podstaw do alokacji. Brak dowodów, niespójny zegar i niepełny przebieg wykluczają próbkę z historii.
- Przy nowej pełnej kampanii porównujemy wyłącznie zakończone raporty o zgodnej sumie kontrolnej, parze, kodzie, profilu generacji i sondzie. Dla tej samej maszyny i hosta mnożymy aktualną cenę po korekcie transferu przez największy z trzech współczynników — 1, iloraz 0,5 i mediany udziału pracy modelu oraz medianę większego z ilorazów czasu i kosztu do prognozy. Dane historyczne mogą pogorszyć pozycję oferty. Nie podwyższają limitów i nie zastępują kwalifikacji. Bez historii obowiązuje cena z uwzględnieniem transferu. Uzasadnienie wyboru zapisuje `history_ranking` w pliku oferty.
- Przykład na zaślepkach dla 60 s najmu i 15 s pracy daje 25% udziału i mnożnik 2. Po zmianie czasu generowania na łączny wynik 33 s pracy udział wynosi 55%. To przykłady testowe.

## Pakiet startowy DEV96 dla Gemmy 12B

W `data/training/gemma-remote/pl-odpowiedz-dev96-20261215` zapisano `request.json`, `campaign.json`, dwa archiwa, `staging` i `launch-readiness.json`. Lokalna migawka Academy `385b7c07de703e05fe01207153b37b7333d29b4e` zawiera pracownika i generator z pomiarem czasu. Tryb `nf4_runtime_v1` przypina ich skróty, panel, wagi i parametry generacji. Biblioteki, Python oraz GPU muszą odpowiadać wynikowi sondy NF4 z tej kampanii.

Jeden najem, profil RTX 5090, automatyczny wybór z bieżących zgodnych ofert po zatwierdzeniu planu. Test `test_launch_offline.py` podmienia kwalifikację, parametry wydajności, nadzór i dostawców tylko w procesie testowym. W symulacji praca modelu zajmuje 1704 z 3119 s na VM (54,6%). Z obiema recenzjami prognoza wynosi 3479 s i 0,694233 USD. Zapas wynosi 121 s. Przy potwierdzaniu narzutu startowego uwzględnić wysyłkę środowiska poza archiwami.

Przed najmem potwierdzić parametry wykonania i trasę drugiej opinii, przeprowadzić rzeczywistą kwalifikację recenzenta dla rubryki v2 i zweryfikować budżety obu recenzji. Dopiero po pozytywnym wyniku odblokować konfigurację i zatwierdzić skrót przeliczonego planu. W pakiecie pozostają `automatic_start=false` i `qualified=false`. Trening wymaga jeszcze potwierdzenia luki przez sondę NF4.

## DEV96 v3 – oddzielne historie i pomiar na jednym najmie (2026-12-16)

Pakiet `data/training/gemma-remote/pl-odpowiedz-dev96-v3-20261216` zastępuje v2 w przygotowaniach. Migawka Academy `0933ffe08a7b70ce72845712a33ccdcfa2b3ebb7`. Zachowano poprzednie pokwitowania i wynik v2 (66/72). Zmiana protokołu wymaga nowej kwalifikacji.

Rubryka z `<!-- academy:isolated-v1 -->` wysyła każdy anonimowy wariant osobno. Academy lokalnie łączy wyniki po sprawdzeniu numerów tur. Błąd krytyczny wymaga kategorii, uzasadnienia i cytatu z odpowiedzi w tej samej turze. Trafność interpretacji sprawdza kalibracja. Na zaślepkach odtworzenie z pokwitowań przeszło przy 72/72 i odrzuciło 70/72 po przeniesieniu błędu do sąsiedniej tury.

Do drugiej opinii wybrano warunkowo `qwen/qwen4-35b-a3b` przez `darkbloom/int4` bez zastępczej trasy. Podstawą jest zapisany katalog z v2. Przy 96 ocenach po 1400 tokenów wejścia i 180 wyjścia symulacja daje 0,005714 USD za drugą opinię i 0,02208 USD za główną. Limit na każdą wynosi 0,025 USD i 180 s. Przy szeregowym wykonaniu potrzeba średnio najwyżej 1,875 s na żądanie z narzutem. Cena, dostępność, jakość i czas odpowiedzi wymagają potwierdzenia.

Tryb `same_lease_v1` dopuszcza wykonalną prognozę przed najmem. Sonda NF4 mierzy 24 tury i musi wykazać lukę przed treningiem kontroli. Archiwum kontroli dostarcza czas aktualizacji, a DEV uzupełnia pomiary generacji. Przed kolejnymi etapami kontroler przyjmuje wolniejsze tempo z prognozy i pomiarów, zachowując 580 s na odbiór, interwencję i zamknięcie. Brak wiarygodnych danych lub czasu blokuje start następnego etapu. Nie przerywa treningu i nie nakazuje usuwania VM. Dowody trafiają do `performance-<stage>.json`, przy blokadzie sprawdzić też `window-stop.json`.

Symulacja na zapisanej ofercie RTX 5090 daje 3479 s i 0,694233 USD przy limitach 3600 s i 1,05 USD. Zakłada 3 s na turę i 8 s na aktualizację. Wydajność GPU pozostaje niepotwierdzona. Nie planować osobnego najmu pomiarowego.

Start wyłączony. Pakiet kalibracji zawiera 24 warianty i 72 oceny tur. Z limitu 0,012 USD pozostało 0,00379315 USD. Suma maksymalnych rezerwacji v3 to 0,0230019 USD. Przed kwalifikacją sprawdzić budżet, bez automatycznego podnoszenia limitu. Przed najmem wymagane są kwalifikacja, potwierdzenie drugiej trasy, bieżąca oferta, włączenie startu i zatwierdzenie skrótu przeliczonego planu.
