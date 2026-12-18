# Academy · roadmapa zdalnego szkolenia polskiego czatu

17.12.2026 · Następny etap to [PR 5 · Jedno zlecenie przygotowania DEV96](polski-czat-kampania-zdalna.md#pr-5--jedno-zlecenie-przygotowania-dev96). [Plan kampanii i kryteria jakości](polski-czat-kampania-zdalna.md).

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

### DEV96 v4 · odtworzenie oceny z archiwum

Polecenie modułu `gemma_dev96_calibration` z opcją `--audit-archive KATALOG` odtwarza żądania według zamrożonego pakietu i porównuje dostępne pokwitowania z kluczem. Opcję można podać wielokrotnie. Zgodność całego żądania, w tym rubryki, historii wariantu i trasy recenzenta, jest wymagana do wykorzystania odpowiedzi. Raport pokazuje rozbieżności ocen oraz pokwitowania brakujące, wadliwe i sprzeczne. Tryb audytu nie wystawia dowodu dopuszczenia.

[Odtworzenie zapisów v3 i v4](../../../data/training/gemma-remote/pl-odpowiedz-dev96-v3-20261216/qualification-luna-v4/archive-replay.json) rozliczyło 23 ważne odpowiedzi v4. Zgodność wyniosła 66/69 ocen tur i nie wykryto rozbieżności flag krytycznych w dostępnych turach. Dwa fałszywe odrzucenia dotyczą interpretacji równoważnych dyspozycji. Jedno fałszywe zaliczenie dotyczy pominięcia wcześniejszego ustalenia o ewidencji. Jeden wariant ma ucięte pokwitowanie, co pozostawia trzy tury bez oceny. Żadne pokwitowanie v3 nie odpowiada dokładnemu żądaniu v4.

### DEV96 v4 · weryfikacja źródłowa po odtworzeniu

W trybie `--audit-archive` opcja `--arbitration-output PLIK` zapisuje pakiet dla spornych tur i niepełnych pokwitowań. Każda pozycja zawiera historię do danej tury, odpowiedzi jednego wariantu i bieżące kryteria. Recenzent otrzymuje wyłącznie ten pakiet. Raport diagnostyczny zawiera klucz i pozostaje po stronie operatora. Opcja `--decisions PLIK` wiąże decyzje ze skrótem pakietu i identyfikatorem pozycji. Braki pozostają w `pending`. Powtórzone decyzje, sprzeczność z wymogiem dosłownym i niepoparte cytatem błędy krytyczne blokują przyjęcie decyzji. Sygnały dopasowania słów pomagają znaleźć dowód. Samo pominięcie frazy wymaga sprawdzenia znaczenia.

[Przegląd źródłowy](../../../data/training/gemma-remote/pl-odpowiedz-dev96-v3-20261216/qualification-luna-v4/source-review.json) objął sześć tur. Zapis warunku przekazuje wymaganą kolejność działań. Czas przyszły w kontekście planu zachowuje status, o ile nie dodaje gwarancji lub potwierdzenia wykonania. Nowe miejsce docelowe nie uchyla wcześniejszego obowiązku ewidencji. Wszystkie trzy odpowiedzi z wariantu z uciętą recenzją zachowują dosłowne zdanie i dyspozycje.

Weryfikacja Codex z widocznym kluczem dała pięć zaliczeń i jedno odrzucenie zgodne z odniesieniem. Wynik Luny pozostaje 66/69 oraz trzy brakujące oceny. Do niezależnej weryfikacji przygotowano [pakiet sześciu tur](../../../data/training/gemma-remote/pl-odpowiedz-dev96-v3-20261216/qualification-luna-v4/arbitration.json). Dalszy etap to niezależna ocena tego pakietu i oddzielna walidacja wieloetapowej oceny przed użyciem w kampanii. Samodzielna kwalifikacja wymaga 72/72. Academy `6727af5`, lokalne zmiany w kalibracji, testach i dokumentacji. Koszt 0 USD, bez aktywacji zasobów.

### DEV96 v4 · niezależne rozstrzygnięcie i decyzja kampanii

Oddzielny recenzent Codex w nowym kontekście otrzymał tylko pakiet arbitrażowy. [Sześć decyzji](../../../data/training/gemma-remote/pl-odpowiedz-dev96-v3-20261216/qualification-luna-v4/blind-decisions.json) zostało powiązanych z pakietem i sprawdzonych po ocenie. Wszystkie zgadzają się z kluczem i przeglądem źródłowym. Pominięcie wpisu do ewidencji wymaga odrzucenia. Pozostałe pięć tur spełnia dyspozycje. Dobór obejmował znane spory i braki. Wynik opisuje rozstrzygnięcie tych przypadków, a oszacowanie skuteczności arbitrażu na nowych rodzinach pozostaje otwarte.

Kontroler DEV96 wymaga teraz zgodności numerów błędnych tur w próbce drugiej opinii i sprawdza ponownie zgodność tur kwalifikacji przy decyzji. [Próby kontrolera na zaślepkach](../../../data/training/gemma-remote/pl-odpowiedz-dev96-v3-20261216/qualification-luna-v4/dev96-turn-disagreement-stubs.json) dla bazy, kontroli i kandydata dały za każdym razem `unresolved` i `keep_parent` przy przesunięciu błędu o turę. Zestaw testów modułu obejmuje także restart, uszkodzone dowody, regresję i ścieżkę potwierdzenia.

Stan roboczy Academy na `6727af5`. Koszt usług kampanii 0 USD, bez uruchamiania zasobów. Ocena Codex jest niezależna kontekstowo. Kampania nadal wymaga dowodu od odrębnego recenzenta oraz kwalifikacji zgodnej z rubryką. Surowy wynik Luny 66/69 i trzy brakujące oceny.

[Retrospektywna próba wyboru tur bez klucza](../../../data/training/gemma-remote/pl-odpowiedz-dev96-v3-20261216/qualification-luna-v4/routing-audit.json) wskazała 20/72 tur w 13/24 wariantach. Reguła kierowała do sprawdzenia brak poprawnego pokwitowania (3), odrzucenie przez recenzenta (9) albo brak potwierdzenia kryterium przy zaliczeniu (8). Po porównaniu z kluczem w tej grupie znalazły się wszystkie trzy rozbieżności i trzy tury bez ocen. Wybór sześciu pozycji do wcześniejszego arbitrażu korzystał z wiedzy o rozbieżnościach. Do planowania obciążenia uwzględnić szerszą grupę. Przed włączeniem automatycznego wyboru sprawdzić pokrycie na rozłącznych zapisach i uwzględnić losową kontrolę pozostałych przypadków.

### DEV96 · automatyczne kierowanie tur do drugiej opinii · 16 grudnia 2026

Academy `6727af5`, lokalne zmiany kontrolera, testów i dokumentacji. Po weryfikacji pierwszej opinii kontroler przypisuje oceny do anonimowych wariantów według klucza. Odrzucenie, ucięcie, nierozstrzygnięcie lub brak potwierdzenia kryterium wskazuje turę do sprawdzenia. Przyczyny zostają w `blind/routing.json`. Recenzent otrzymuje wszystkie warianty wybranej rodziny z odrębnymi historiami. Pozostają obowiązkowy audyt, zyski, straty, błędy krytyczne i jedna dodatkowa rodzina kontrolna z pozostałych, losowana powtarzalnie według skrótu pakietu. Przy decyzji ponownie sprawdzamy wybór i zapis przyczyn. Brak pełnego pokwitowania blokuje decyzję do wyjaśnienia.

[Raport offline](../../../data/training/gemma-remote/pl-odpowiedz-dev96-v3-20261216/routing-dev96-offline.json) i [odtworzenie](../../../data/training/gemma-remote/pl-odpowiedz-dev96-v3-20261216/replay_routing_offline.py). Archiwum v3 jest rozłączne z v4, DEV i NF4 według rodzin, konstrukcji i sekwencji tur. Selekcja przed odczytem klucza ocen objęła 10/72 tur, 9/24 wariantów i 8/8 rodzin. Oba błędne odrzucenia trafiły do kolejki, pozostałe osiem odrzuceń było poprawnych. Brak błędnych zaliczeń w archiwum ogranicza wniosek. Po rozszerzeniu do rodzin pozostają 24/24 zlecenia. Na zaślepkach szkic z audytem po jednej rodzinie na kompetencję i kontrolą wymagał 15/96 zleceń dla odpowiedzi wzorcowych oraz 27/96 po wprowadzeniu czterech pustych finałów poza audytem. Wykryto 4/4. Zasięg wyboru nie mierzy jakości drugiego recenzenta.

Zamrożony plan nadal obejmuje 32 rodziny, po 96 zleceń w każdej opinii. Symulacja RTX 5090 daje 3119 s i 0,644233 USD za najem z transferem. Po doliczeniu dwóch okien po 180 s i 0,025 USD wychodzi 3479 s i 0,694233 USD, rezerwacja 0,715067 USD. Ekstrapolacja sekwencyjna z 24 zleceń Luny przy pełnej rezerwie drugiej opinii daje dla v3 3798 s i 0,695410 USD, dla niekompletnego v4 3891 s i 0,687123 USD. Zaokrąglenie w górę do sekundy i mikro USD. Obie projekcje przekraczają godzinę, v3 przekracza też limit pierwszej opinii. Koszt wykonanych prób 0 USD, zasoby nieuruchomione. Kolejny krok to ograniczona współbieżność recenzji na zaślepkach z kontrolą budżetu, wznowień i pokwitowań oraz walidacja błędnych zaliczeń na rozłącznych zapisach. Kwalifikacja i start pozostają zablokowane.

### DEV96 · równoległa ocena i wznowienie · 16 grudnia 2026

Academy `6727af5`, lokalne zmiany w kontrolerze, wykonawcy ocen i testach. Każda opinia DEV96 ma do czterech równoległych żądań. Druga zaczyna się po wyborze rodzin na podstawie pierwszej. Koszt otrzymanych odpowiedzi i maksymalne rezerwacje aktywnych żądań ograniczają kolejkę. Przed wysłaniem zapisujemy rezerwację. Przy wznowieniu sprawdzamy cały pakiet i rozliczamy unikalne pokwitowania, również spoza kolejności. Niepewny wynik wymaga uzgodnienia z rejestrem. STOP i upływ terminu blokują dalsze wysyłanie.

[Raport](../../../data/training/gemma-remote/pl-odpowiedz-dev96-v3-20261216/parallel-dev96-offline.json) · [Testy](../tests/relocated_training/test_gemma_parallel_review.py). Dwa przebiegi po 96 zleceń na zaślepkach HTTP. Model czasu używa czterech równoległych miejsc. Dla pierwszej opinii przyjęto 187 mikro USD za zlecenie i przybliżone odstępy zapisów pokwitowań v4 powtórzone cztery razy. Stałe grupy dałyby 196.0 s, płynna kolejka 152,8 s. Druga opinia przy założeniu 200 mikro USD i 6,5 s za zlecenie daje 156 s. Symulacja RTX 5090 z transferem i rezerwami zajmuje 3119 s i kosztuje 0,644233 USD. Łącznie 3427,8 s i 0,681385 USD. Zapas 172,2 s i 0,368615 USD. Każda opinia ma własne 180 s i 0,025 USD. W droższym scenariuszu 273 mikro USD kontroler zatrzymał się po 88/96 przy 0,024024 USD, gdy zabrakło miejsca na rezerwację.

Wynik warunkowy. Czas na podstawie archiwum i założeń nie uwzględnia rzeczywistych ograniczeń współbieżności dostawcy. Koszt usług 0 USD, brak aktywnych zasobów. Bez zmian zamrożonego zlecenia i statusu kwalifikacji. Następnie sprawdzić pokrycie błędnych zaliczeń na rozłącznych zapisach i potwierdzić trasę drugiej opinii przed decyzją o starcie.

### DEV96 v5 · wspólne błędy i odświeżenie kampanii

[Raport i pakiet v5](../../../data/training/gemma-remote/pl-odpowiedz-dev96-v5-20261216/README.md) zawiera aktualną migawkę Academy, rubrykę v4 i profil GPT-5.4 mini przez Azure do drugiej opinii offline. Mini powtórzył 14 z 15 historycznych błędnych zaliczeń Luny. Jawna sprzeczność z kryterium blokuje teraz przejście do potwierdzenia nawet przy zgodności modeli. Ocena operacyjna nadal zablokowana. Zaślepka mini zatrzymała się po 9/96 przy obecnym limicie, a przy symulowanym 0,20 USD ukończyła 96/96. Prognoza całej kampanii 0,844873 USD. Czas i kwalifikacja pary pozostają niepotwierdzone. Nie zmieniono limitów ani nie powtórzono kwalifikacji. Wydatek 0 USD. Następnie ustalić na zapisach źródłowych, czy druga opinia wnosi wystarczającą wartość przy wspólnych błędach.

### DEV96 · selekcja tur i kontrola źródeł · 16 grudnia 2026

Academy 6727af5, zmiany robocze. [Test selekcji](../tests/relocated_training/test_gemma_parallel_review.py) i [wynik offline](../../../data/training/gemma-remote/pl-odpowiedz-dev96-v5-20261216/selective-review-offline.json). Nowy plan DEV96 z rubryką izolowaną może ustawić `selective_review` na `true`. Zamrożona v5 zachowuje 32 rodziny audytu. Symulacja przyjęła jedną rodzinę według najmniejszego skrótu jej identyfikatora. Rodziny audytu są oceniane w całości. Gdy żadna nie jest czysta, dochodzi dostępna czysta kontrola. Pozostałe rozmowy otrzymują wspólną listę spornych tur trzech anonimowych wariantów. Recenzent widzi historię do ostatniej wybranej tury, bez powodów selekcji. Kontroler odtwarza wybór i sprawdza oznaczenia krytyczne według pierwotnych numerów.

Sprawdzamy jawne kryteria, w tym dosłowne zdania, puste odpowiedzi, wybrane bezpośrednie dyspozycje jednowierszowe i kody literowo-liczbowe podane przez użytkownika i wymagane we wszystkich dopuszczonych wersjach. Konflikt blokuje potwierdzenie przy zgodzie recenzentów. Brak rozpoznanej parafrazy kieruje do opinii. Nie rozstrzygamy automatycznie dowolnych wymagań semantycznych.

- Wzorce bez alarmów, 288/288 pojedynczych podmian na niepowiązany tekst trafiło do oceny. To próba techniczna. Nie mierzy wykrywalności subtelnych błędów językowych.
- Pominięcie kodu w turze drugiej zablokowało potwierdzenie. Zaślepki HTTP wykonały 96 × 230 i 6 × 1860 mikro USD. Razem z symulacją najmu 644233 mikro USD daje to 0,677473 USD. Przy obu pełnych oknach ocen 3119 + 360 = 3479 s. Ponowienie nie wysłało nowych żądań. Pełny audyt kosztowałby 0,844873 USD i przekroczyłby osobny limit drugiej opinii.
- Sześć sporów wymagało 21 zleceń. Po 9 i 0,01674 USD pozostało za mało na kolejną rezerwację w limicie 0,025 USD. Wynik niepełny, bez zgody na kontynuację. Następnie oszacować rozkład liczby sporów na zapisach z wejściami i kryteriami. Nie obniżać wymagań w trakcie kampanii.

Rzeczywisty wydatek 0 USD, brak aktywnych zasobów. Bez zmian kwalifikacji i bez uruchomienia kampanii.

### DEV96 · obciążenie z archiwum i prognoza kosztu · 16 grudnia 2026

Academy 6727af5, zmiany robocze. [Odtworzenie](../../../data/training/gemma-remote/pl-odpowiedz-dev96-v5-20261216/archive_demand.py) i [wyniki](../../../data/training/gemma-remote/pl-odpowiedz-dev96-v5-20261216/archive-demand.json). Uruchom skrypt z katalogu Venoma z ENV_FILE=/dev/null i modułem Academy w PYTHONPATH. Używa wyłącznie lokalnych plików. Dwa panele kalibracyjne są rozłączne między sobą i względem DEV96. Zawierają celowo błędne warianty, dlatego służą do próby obciążenia. Nie znamy częstości sporów po treningu.

| Panel | Wybrane tury | Rozbieżności znalezione | Warianty ze sporem | Rodziny | Prognoza kampanii USD |
| --- | --- | --- | --- | --- | --- |
| v3 | 10/72 | 2/2 | 9/24 | 8/8 | 0,8489693 |
| v4 | 20/72 | 3/3 | 13/24 | 8/8 | 0,84068272 |

W v4 trzy tury bez poprawnego pokwitowania są wśród 20 sygnałów. Nie wliczamy ich do 69 ocen porównanych z kluczem. W działającej kampanii niekompletna pierwsza opinia wymaga uzgodnienia przed drugą. Wykrycie sporu nie dowodzi poprawności jego rozstrzygnięcia.

Ekstrapolacja czterech takich paneli z osobnymi historiami daje 96 wywołań drugiej opinii. Mini przy 0,00186 USD za wywołanie kosztuje 0,17856 USD. Starsze archiwum zawiera 240 wpisów w 177 grupach, z czego 63 mają różne ceny. Przy równych wagach grup koszt 96 wywołań wynosiłby 0,200035 USD. To analiza wrażliwości z innego protokołu. Sama zmiana na sporne warianty bez audytu daje 36 lub 52 żądania za 0,06696 lub 0,09672 USD. Limit 0,025 USD pozostaje przekroczony. Także pierwsza opinia v3 po przeskalowaniu daje 0,0261763 USD. Łączna prognoza mieści się w 1,05 USD, ale limity etapów obowiązują niezależnie.

W selektywnym trybie DEV96 z Mini kontroler przed wysyłką zapisuje `budget-forecast.json` w katalogu drugiej opinii. Odejmuje już potwierdzone zlecenia, zachowuje koszty własne, porządkuje rezerwacje malejąco i sprawdza możliwość ukończenia nawet kolejno. Przy przekroczeniu zwraca `job_budget_forecast` przed pobraniem klucza. Nadal obowiązują bieżące limity i uzgadnianie niepewnych pokwitowań. W teście 21 zleceń, w tym 6 z pamięci, wymagało jeszcze 0,02790 USD. Wysłano zero nowych żądań. Poprzedni wynik 9 wysłanych opisuje stan sprzed tej zmiany.

91 testów Academy na zaślepkach przeszło. Wydatek 0 USD, bez zasobów, bez zmian v5 i kwalifikacji. Następnie sprawdzić offline osobne rozliczenie opinii w ramach całego budżetu z rezerwą na zamknięcie najmu i ponownie oszacować wartość Mini przy wspólnych błędach. Nie zmieniono limitów ani zgody na start.

### DEV96 · wspólny budżet najmu i ocen · 16 grudnia 2026

Academy 6727af5, zmiany robocze. [Wynik i ustawienia wariantu offline](../../../data/training/gemma-remote/pl-odpowiedz-dev96-v5-20261216/pooled-budget-offline.json), [symulacja](../../../data/training/gemma-remote/pl-odpowiedz-dev96-v5-20261216/pooled_budget_offline.py), [wybór oferty na zaślepce](../../../data/training/gemma-remote/pl-odpowiedz-dev96-v5-20261216/test_budget_launch_offline.py). Zamrożony plan v5 pozostaje bez zmian. Nowy plan może włączyć `review_reserves_microusd` w campaign.json, z polami `review` i `independent`. Ustawienia podlegają zatwierdzeniu wraz ze skrótem planu. Brak pola zachowuje dotychczasowe limity.

Przyjęto rezerwy 30 000 i 220 000 mikro USD. Kontroler bierze niższy limit z wniosku i polityki kompetencji. Po odjęciu obu rezerw obniża pułap ofert i najmu do 800 000 mikro USD. Przygotowanie odrzuca zbyt mały budżet na cały najem. Wyliczona rezerwa najmu to 665 067 mikro USD. Okna na interwencję, odbiór i zamknięcie pozostają w planie. Przed najmem kontroler sprawdza skonfigurowane limity dostawcy. Nie podnosi ich. Po zwolnieniu hosta zachowuje pełną rezerwę najmu niezależnie od wstępnej faktury. Druga opinia może przejąć oszczędność z pierwszej w granicach limitów dostawcy.

| Zaślepka | Zlecenia | Przydział USD | Koszt USD | Czas modelowany |
| --- | ---: | ---: | ---: | ---: |
| Host z transferem | 1 | 0,800000 | 0,644233 | 3119 s |
| Luna | 96 | 0,030000 | 0,026208 | 152,8 s |
| Mini | 96 | 0,223792 | 0,200064 | 162,5 s |

Razem 0,870505 USD i 3434,3 s. Przy wykorzystaniu pełnego limitu hosta 1,026272 USD. Rezerwacja czasu 3240 + 180 + 180 = 3600 s. Założenia obejmują 273 i 2084 mikro USD na zlecenie, cztery miejsca, powtórzenie 24 archiwalnych odstępów Luny i 6,5 s dla Mini. To symulacja bez gwarancji rzeczywistych opóźnień i cen. Zaślepka dostawcy miała limit rozmowy 0,25 USD. Przy 0,025 USD sprawdzono odmowę przed wyborem oferty. Powtórzenie fal nie wygenerowało dodatkowych żądań.

113 testów modułu z odpowiednimi wersjami danych i osobny test wyboru hosta przeszły. Koszt rzeczywisty 0 USD, bez aktywnych zasobów. Następnie ocenić na zachowanych zapisach przyrost jakości Mini względem kontroli źródeł i ustalić potrzebny zakres niezależnej opinii przed zatwierdzeniem nowego planu. Kwalifikacja oraz automatyczny start pozostają zablokowane.

### DEV96 v6 · druga opinia i plan do zatwierdzenia · 16 grudnia 2026

[Porównanie archiwalne, budżet i warunki decyzji](dev96-v6-20261216.md). Mini wskazał 28 z 36 poprawnych rozmów odrzuconych przez Lunę, ale zakwestionował też 6 poprawnych akceptacji. Projekt v6 przewiduje selekcję sporów i audyt czterech rodzin z rezerwą na wszystkie 96 ocen. Cztery testy na zaślepkach przeszły. Pełna symulacja 0,870505 USD i 3434,3 s. Koszt rzeczywisty 0 USD. Następnie zatwierdzić zakres v6 i sprawdzić brakujące dowody przed odrębną decyzją wykonawczą. Start pozostaje zablokowany.

### DEV96 v6 · weryfikacja przed najmem · 16 grudnia 2026

**Wstrzymać najem.** Zakres v6 pozostaje podstawą przygotowań. Brak zgody wykonawczej. Bez zmian limitów, konfiguracji startowej i kwalifikacji. Academy 6727af5 ze zmianami roboczymi. [Plan](dev96-v6-20261216.md) i [lokalny wynik kontroli](../../../data/training/gemma-remote/pl-odpowiedz-dev96-v6-20261216/qualification-audit.json).

- Odtworzono żądania Luny dla rubryki v6 na zamrożonym kluczu v4. Zgodne skróty recenzenta, rubryki, kalibracji, DEV i NF4. Sprawdzono rozłączność kalibracji względem obu paneli. W ośmiu katalogach 20 zgodnych rozmów, 3 rozbieżne i 1 ucięta. Z 69 ocen 66 zgodnych, 1 błędna akceptacja i 2 błędne odrzucenia. Oba starsze dowody z 13 i 14 grudnia odpadają już przy porównaniu identyfikatora protokołu recenzenta. Zachowują wartość historyczną.
- Sześć tur potwierdzono ponownie z zapisanych decyzji niezależnych i źródłowych. Przy samodzielnej ocenie Luny samo uzupełnienie ucięcia da najwyżej 69/72. Nie powtarzać serii ani samego ucięcia. Nie zastępować werdyktów Luny kluczem. W kontrolerze nadal obowiązuje dokładna zgodność dla kwalifikacji.
- Przygotowano lokalne mini-delta-blind.json oraz oddzielny mini-delta-key.json. Sześć spornych lub brakujących tur i obie krytyczne tury kontrolne dają 6 izolowanych żądań Mini z historią do ocenianej tury. Brak identycznych pokwitowań we wskazanych katalogach. Modelowany koszt 0,012504 USD, suma maksymalnych rezerw 0,050076 USD, największe żądanie 0,0085485 USD. Kwoty dotyczą oddzielnego ewentualnego pomiaru, poza zatwierdzaniem najmu. To dobór celowy, bez dowodu generalizacji. Nie wysyłać pakietu, dopóki wynik nie będzie mógł wpłynąć na decyzję.
- Odczytane lokalne wartości .env.dev to 0,01 USD na wiadomość, 0,03 na rozmowę i 0,10 dziennie. Dla projektu v6 kontroler wymaga co najmniej 0,22 na rozmowę oraz 0,25 dziennie przy rezerwach 0,03 i 0,22. Oba niższe limity niezależnie blokują autoryzację. Sprawdzenie dotyczy pliku i zaślepek, bez potwierdzenia bieżącego salda, aktywnej konfiguracji procesu, dostępności Azure lub ofert Vast.
- Z katalogu Venoma uruchomiono .venv/bin/python qualification_audit.py i .venv/bin/python -m pytest -q --import-mode=importlib test_delta_offline.py ze ścieżkami w lokalnym pakiecie v6. 5 testów przeszło, w tym kontrola odmowy po zmianie dostawcy, ucięciu i przekroczeniu kosztu. Zaślepki korzystały z klucza odpowiedzi. Wynik potwierdza obsługę protokołu, bez pomiaru trafności Mini. Koszt rzeczywisty 0 USD. Nie uruchomiono zasobów. Bez FINAL48.

**Następny etap** — wydzielić osobną kwalifikację procesu wieloetapowego na zaślepkach, z zachowaniem 72/72 dla samodzielnej Luny. Zablokować decyzję przy braku pokwitowań, wspólnym błędzie krytycznym lub nierozstrzygnięciu. Sprawdzić na rozłącznych danych, czy proces spełnia próg bez użycia klucza przy wyborze tur. Wymaga osobnego dowodu skuteczności przed dopuszczeniem. Dopiero wtedy zdecydować o zakresie pomiaru Mini, zgodzie na limity i ofercie jednego hosta.

### DEV96 v6 · kwalifikacja procesu wieloetapowego · 16 grudnia 2026

Academy 6727af5, zmiany robocze. [Moduł kwalifikacji](../venom_module_academy/services/training_experiments/gemma_process_qualification.py) i [testy](../tests/relocated_training/test_gemma_process_qualification.py). [Odtworzenie](../../../data/training/gemma-remote/pl-odpowiedz-dev96-v6-20261216/process-qualification.json) oraz [dwie symulacje](../../../data/training/gemma-remote/pl-odpowiedz-dev96-v6-20261216/process-stubs.json) pozostają lokalne.

**Decyzja — proces niezakwalifikowany.** To osobna kontrola offline, bez zapisu qualification.json, zmiany wymogu samodzielnej kwalifikacji Luny lub prawa uruchomienia najmu. Jako próg procesu przyjęto co najmniej dwa rozłączne panele na aktualnej rubryce, każdy z pełną zgodnością 72/72, w tym dokładnymi pozycjami błędów krytycznych. Panel historyczny służy wyłącznie do diagnozy. Nawet dodatni raport nie jest zgodą na awans ani dowodem pochodzenia zaślepek od dostawcy.

Moduł sprawdza pokrycie czterech kompetencji oraz rozłączność rodzin, konstrukcji i sekwencji dyspozycji między panelami, DEV96 i NF4. Odtwarza żądania według ich skrótów, kontroluje model, dostawcę, koszt i kompletność. Przed odczytem klucza stosuje selekcję kontrolera z audytem po jednej rodzinie na kompetencję, wybiera te same tury dla trzech wariantów i sprawdza opinie. Następnie weryfikuje powiązanie pakietu, intencji, odpowiedzi i klucza oraz porównuje wynik ze wzorcem. Sprzeczność ze źródłem, brak wymaganej oceny lub spór zatrzymuje rozstrzygnięcie. Wspólny błędny werdykt obniża wynik także bez sygnału z kontroli źródeł. Nie zastępuj ocen recenzenta kluczem.

| Panel | Błędy Luny wskazane do sprawdzenia | Brak oceny Luny | Wybrane tury z audytem | Zgodne pokwitowania Mini |
| --- | ---: | ---: | ---: | ---: |
| v3, starsza rubryka | 2/2 | 0 | 48/72 | 0/24 |
| v4, rubryka v6 | 3/3 | 3 | 57/72 | 0/24 |

Selekcja objęła 5/5 błędów i 3/3 braki. W obu panelach wszystkie rodziny zawierają wariant błędny, więc ograniczenie zakresu tur do 105/144 nie zmniejszyło liczby zleceń. Sam mechanizm blokowania jawnych sprzeczności ze źródłem nie zablokował tu żadnej tury. Bez pokwitowań drugiej opinii 105 tur pozostaje nierozstrzygniętych.

| Zaślepka zamiast Mini | Zgodne | Błędne | Nierozstrzygnięte |
| --- | ---: | ---: | ---: |
| Powtarza ocenę Luny | 136 | 5 | 3 |
| Stosuje kryteria źródłowe bez klasyfikacji krytyczności | 119 | 0 | 25 |

Żadna z tych zaślepek nie korzystała z klucza przy formułowaniu odpowiedzi. Wynik drugiej oznacza 82,6% pokrycia rozstrzygnięciami. Zatrzymanie błędu nie oznacza poprawienia werdyktu. Tabela nie mierzy jakości Mini. Testy syntetyczne osobno obejmują komplet prawidłowych odpowiedzi, rozbieżności, zgodny błąd krytyczny, brak pokwitowań, złą trasę, zmianę klucza, zmianę odpowiedzi i nakładanie się paneli.

Odtworzenie z katalogu Venoma z ENV_FILE=/dev/null i PYTHONPATH obejmującym Academy oraz Venom. Argumenty --archive wskazują kolejno przygotowany pakiet, rubrykę pierwotną oraz katalogi pokwitowań pierwszej i drugiej opinii. Dla drugiej opinii moduł zawsze buduje żądanie z rubryką kampanii.

```bash
base=data/training/gemma-remote
p=$base/pl-odpowiedz-dev96-v3-20261216
q=$p/qualification-luna-v4
v=$base/pl-odpowiedz-dev96-v6-20261216
.venv/bin/python -m venom_module_academy.services.training_experiments.gemma_process_qualification "$v" \
  --archive "$p/calibration-v3" "$p/rubric.md" "$p/calibration-receipts-v3-primary" "$p/calibration-receipts-v3-independent" \
  --archive "$q/prepared" "$q/rubric.md" "$q/receipts-live" "$q/receipts-live"
.venv/bin/python "$v/simulate_process.py"
```

Następny krok to sprawdzenie na zaślepkach reguły rozstrzygania sporów na podstawie niezależnego dowodu, z osobnym pomiarem błędnych akceptacji i odrzuceń. Obecna zasada zgodności nie pozwala naprawić błędu Luny samym głosem Mini. Bez ponawiania pełnej kwalifikacji i bez wysyłania pakietu różnicowego. Koszt rzeczywisty 0 USD, bez uruchomionych zasobów i bez FINAL48.

Walidacja — 9 testów kwalifikacji, 89% pokrycia nowego modułu z gałęziami, 93 testy regresji Academy. Ruff i make pr-fast przeszły. Pokrycie zmienionych linii w bramce hosta N/A, Academy ma własne repozytorium.

## 2026-12-16 · Arbitraż DEV96 na podstawie niezależnych dowodów

Academy, main 6727af5 ze zmianami roboczymi. W kwalifikacji offline `gemma_process_qualification` v2 porównuje wynik przed arbitrażem, po kontroli historii i po wykorzystaniu zaślepionej oceny. `gemma_dispute_evidence` sprawdza poprzednią i bieżącą godzinę albo dosłowny cytat względem polecenia i kryterium. Do zmiany odrzucenia na akceptację wymaga drugiej pozytywnej oceny, zgodnego głosu z zaślepionego przeglądu i spełnienia wszystkich kryteriów. Konflikt ze źródłem, ucięta historia, brak oceny i brak pokwitowania pozostają blokadami arbitrażu. Jawne wstrzymanie głosu przez zaślepkę pozwala jedynie na odrzucenie poparte dowodem.

Wykorzystano dwa wzajemnie rozłączne archiwa, oddzielone także od DEV96 i próby NF4. Są to wcześniej analizowane zapisy. Wynik jest porównaniem na tych samych danych, a jego generalizacja wymaga osobnego sprawdzenia. Oceny Luny pochodzą z archiwum. Zaślepka zastępuje drugą opinię. Klucz służy wyłącznie do walidacji i pomiaru po wyliczeniu decyzji.

| Panel | Otwarte przed | Po kontroli historii | Po obu etapach | Zgodne | Błędne akceptacje / odrzucenia |
| --- | ---: | ---: | ---: | ---: | ---: |
| v3, starsza rubryka | 5 | 4 | 4 | 68/72 | 0 / 0 |
| v4, rubryka v6 | 20 | 18 | 16 | 56/72 | 0 / 0 |
| Razem | 25 | 22 | 20 | 124/144 | 0 / 0 |

Dwie nieaktualne godziny i brak dosłownego zdania potwierdziły trzy odrzucenia. Izolowana ocena v4 potwierdziła poprawną parafrazę i wykryła pominięcie wcześniejszej dyspozycji. Pokrycie wzrosło z 82,6% do 86,1%. Nie było błędów klasyfikacji krytyczności w rozstrzygniętych turach. Trzy tury bez oceny podstawowej pozostały otwarte.

Odtworzenie w środowisku poprzedniej sekcji przez `.venv/bin/python "$v/simulate_disputes.py"`. Raporty lokalne w katalogu v6 to `dispute-stubs.json` i `dispute-qualification.json`. Opcja CLI `--simulate-source` włącza zaślepkę. `--blind` przyjmuje skrót panelu, pakiet, plik decyzji i przypięty skrót decyzji. Z archiwalnego blind-decisions.json użyto tylko reviewer, packet_sha256 i decisions. Skrót 89b8f18df413836d8d1b4ae7dfcadb49f7ed516141f32ad5841662dea96fa938 wiąże te pola z zapisem. Odtworzenie sprawdza rubrykę, żądanie, wariant, prefiks rozmowy i komplet ocen. Izolacja kontekstu nie potwierdza niezależnego dostawcy. Oba tryby diagnostyczne wykluczają kwalifikację produkcyjną.

Bez zaślepki brakuje 48 pokwitowań drugiej opinii i pozostaje 105 otwartych tur. Następny krok to sprawdzenie arbitrażu na niewykorzystanych rodzinach bieżącej rubryki z zaślepkami, w tym przy błędnej zgodzie recenzentów. Bez ponawiania kwalifikacji modeli. Koszt 0 USD, bez aktywnych zasobów, treningu i FINAL48.

Walidacja obejmowała pytest na 17 testach celowanych i 93 regresjach, Ruff oraz make pr-fast. Wszystkie przeszły. Pokrycie z gałęziami wyniosło 93% dla arbitrażu i 87% dla kwalifikacji. Pokrycie zmienionych linii hosta N/A z uwagi na odrębne repozytorium modułu.

## 2026-12-16 · Generalizacja arbitrażu DEV96 — wynik negatywny

Academy main 6727af5 z dotychczasowymi zmianami roboczymi. Audyt bez zmian w kodzie modułu. Dwa nowe panele A i B po osiem rodzin na rubryce v6. Zamrożono 16 rodzin, po cztery dla każdego obszaru DEV96. Sprawdzono rozłączność identyfikatorów rodzin, konstrukcji, pełnych rozmów i pierwszych poleceń względem pięciu unikalnych paneli DEV96, NF4 i kalibracji oraz rozłączność A z B według dev96.disjoint. Cztery wcześniejsze pakiety kalibracyjne zawierały trzy różne panele. Rozłączność formalna nie wyklucza podobieństwa językowego. Skrót kart 0673ae71e9ec09419d9474f50554680e88e9a39cd14d5852cfd24e35c335dcc7.

W każdej rodzinie dwa poprawne finały i jeden błędny, w tym łącznie sześć krytycznych. Pierwsze dwie tury wspólne dla trzech wariantów. Wyniki liczone wyłącznie na 48 finałach w każdej próbie. W każdym scenariuszu obie lokalne zaślepki oceniły wszystkie finały. Oceny, routing i arbitraż powstały przed odczytem wzorca do pomiaru. Bez przenoszenia głosów ze starego panelu. Wszystkie scenariusze używają tych samych kart i symulują awarie, więc nie mierzą częstości błędów rzeczywistych modeli.

| Zaślepki | Otwarte przed → po | Poprawne po | Błędne akceptacje | Błędne odrzucenia | Tylko błędna krytyczność |
| --- | ---: | ---: | ---: | ---: | ---: |
| Pierwsza sprawdza kryteria, druga zalicza | 14 → 11 | 35 | 2 | 0 | 0 |
| Obie zaliczają | 2 → 2 | 32 | 14 | 0 | 0 |
| Obie odrzucają finały bez oznaczenia krytyczności | 2 → 2 | 8 | 0 | 32 | 6 |

W pierwszej próbie trzy trafne rozstrzygnięcia (dwa cytaty i godzina), zero nowych błędów arbitrażu. Dwa wcześniejsze zgodne błędy krytyczne pozostały przepuszczone. Obecność słowa kluczowego nie wykrywa zamiany ról ani zamiany planu na wykonanie. Dwie inne korekty czasu miały formę oznajmującą poza zakresem detektora. W kolejnej filtr star\\w* potraktował „Start” jako wskazanie przeszłości. Podmiana samego rzeczownika na „Wylot” w osobnej próbie diagnostycznej przywróciła wykrywanie. Nie zmieniano kart ani wyniku.

Przy zgodnym zaliczaniu blokada źródłowa zatrzymała dwa braki kodów. Przeszło 14/16 usterek, w tym 6/6 krytycznych. W resolve zgodność ocen kończy analizę przed kontrolą godziny i cytatu. Wspólne odrzucenie także pomija arbitraż. Selekcja drugiej opinii nie była przyczyną.

Następny etap to kontrola dowodów niezależna od zgodności ocen, z blokowaniem konfliktów, osobnym pomiarem błędnych odrzuceń i próbą na kolejnych nowych rodzinach. Priorytet mają status, role, aktualność pól i wierność cytatu. Nie promować procesu na podstawie tych wyników.

Dowody lokalne w katalogu kampanii v6 pod generalization-v1. Odtworzenie z katalogu Venoma przy ENV_FILE=/dev/null i PYTHONPATH jak wyżej przez `.venv/bin/python "$v/generalization-v1/evaluate_stubs.py"`. Pliki freeze.json i report.json przechowują skróty, wyniki i decyzje. Testy pytest dla test_gemma_process_qualification.py i test_gemma_dispute_evidence.py przeszły 17/17. Bramka hosta i pokrycie zmienionych linii N/A, w repozytorium zmieniono tylko dokumentację. Koszt 0 USD, bez usług, najmu, treningu i FINAL48.

## 2026-12-16 · Kontrola zgodnych ocen DEV96

Academy main 6727af5 ze zmianami roboczymi. Kontrola w gemma_pair_review.route bada każdą turę wariantu na podstawie dostępnej historii, odpowiedzi i kryteriów, również poza próbką drugiej opinii. Działa w trybie pełnym i selektywnym. Pomija głosy przypisane do skrótu odpowiedzi. Wynik i skrót dowodu zostają w lokalnym routingu. Recenzent nie otrzymuje tych informacji. Przy braku potwierdzenia akceptacji lub odrzucenia reconcile_evidence wstrzymuje decyzję o poprawie, regresji lub braku poprawy i zachowuje model nadrzędny. Kwalifikacja offline v3 liczy takie tury oddzielnie. Zachowano blokadę przy brakujących pokwitowaniach. Rozpoznawanie zmian godzin uwzględnia też część dyspozycji oznajmujących. Filtr odniesień do przeszłości nie myli już początku słowa „Start” ze słowem „stary”.

Dwa zamrożone panele A i B, 16 nowych rodzin po cztery na kompetencję, rozłączne według dev96.disjoint między sobą oraz względem siedmiu wcześniejszych unikalnych paneli. Dodatkowo porównano pierwsze polecenia z archiwum. Skrót kart ef0942e2cbd470432ad6ab29f65ace47667c99e0026d4301ed260169b47e2bf2. Te same 48 finałów oceniono w trzech scenariuszach awarii zaślepek. Każdy obejmuje 32 poprawne i 16 błędnych finałów, w tym 6 krytycznych. Poniżej porównanie tego samego arbitrażu bez kontroli zgodności i z nią (unguarded → actual). Powtórzone tury pośrednie pominięto w tabeli.

| Zaślepki | Fałszywe akceptacje | Fałszywe odrzucenia | Poprawne decyzje | Wstrzymane |
| --- | ---: | ---: | ---: | ---: |
| Kontrola kryteriów i druga opinia zawsze pozytywna | 2 → 0 | 0 → 0 | 36 → 32 | 10 → 16 |
| Obie zaliczają | 14 → 0 | 0 → 0 | 32 → 28 | 2 → 20 |
| Obie odrzucają bez oznaczenia krytyczności | 0 → 0 | 32 → 0 | 8 → 2 | 2 → 46 |

W trzeciej próbie wstrzymano również sześć odrzuceń o błędnej krytyczności. Zero błędów uzyskano przez wstrzymanie decyzji. Sama kontrola zgodności nie zmieniła żadnego werdyktu na przeciwny. W pierwszej próbie osobny arbitraż poprawnie rozstrzygnął cztery spory dotyczące godzin i cytatów. W dwóch pierwszych scenariuszach utracono po cztery trafne decyzje, bo sam rzeczownik nie potwierdza ról ani statusu. W trzecim sześć uzasadnionych odrzuceń miało za słabe potwierdzenie. Na wzorcach v6 nie było wstrzymań w obu trybach (96 tur DEV i 24 próby NF4, każda powielona w trzech ramionach). Wynik ze sztucznych awarii nie mierzy jakości modeli. Rodziny są nowe, ale zawierają podobne konstrukcje językowe. Dopasowanie fraz nie wyklucza wszystkich błędów znaczeniowych.

Lokalne artefakty w katalogu v6/generalization-v2. Odtworzenie z katalogu Venoma jak wyżej przez `.venv/bin/python "$v/generalization-v2/verify_final.py"`. Pliki freeze-final.json i report-final.json obejmują wersję po rozszerzeniu na tryb pełny. Sprawdzono zgodność kart, pakietów, wyników i decyzji z pierwszym przebiegiem selektywnym. Brak promocji i wydatków, bez usług, najmu, treningu i FINAL48.

Następny etap to wzbogacenie kryteriów o to, kto komu zleca działanie, jego status i jawne sprzeczności z dyspozycją. Mierzyć odzyskane poprawne rozstrzygnięcia przy zerze fałszywych akceptacji i odrzuceń na kolejnych rodzinach. Nie traktować wstrzymania wszystkich ocen jako sukcesu kwalifikacji.

Walidacja przeszła. Pytest objął 27 testów celowanych i 93 regresje, po rozszerzeniu trybu pełnego ponownie 16 testów kontrolera i test selekcji na v6. Pokrycie z gałęziami wyniosło 94% dla gemma_dispute_evidence i 87% dla gemma_process_qualification. Ruff, git diff --check oraz make pr-fast przeszły. Pokrycie zmienionych linii w bramce hosta N/A, moduł jest oddzielnym repozytorium.

## 2026-12-16 · Role, status działania i sprzeczne ilości w DEV96

W gemma_dispute_evidence kontrola porównuje z dyspozycją role uczestników i status działania w jednoznacznych konstrukcjach. Przy retencji może potwierdzić odrzucenie za zmianę jednej jawnej ilości przy tej samej jednostce i przedmiocie. Niejednoznaczność, kilka wartości lub porównanie ograniczają możliwość rozstrzygnięcia. Dopasowanie fragmentu wypowiedzi nie dowodzi zachowania wszystkich późniejszych warunków.

Przed zmianą zamrożono dwa panele po 8 nowych rodzin, rozłączne z wcześniejszymi pakietami. Porównanie dotyczy tych samych 48 finałów (32 poprawne, 16 błędnych, w tym 8 krytycznych). Każdy scenariusz wykorzystuje te same odpowiedzi i zaślepki recenzentów. Wyników wierszy nie sumujemy.

| Scenariusz | Poprawnie rozstrzygnięte przed → po | Wstrzymane przed → po |
| --- | ---: | ---: |
| Spór, druga opinia zalicza | 27 → 38 | 21 → 10 |
| Obie opinie zaliczają | 24 → 32 | 24 → 16 |
| Obie odrzucają bez oznaczenia krytyczności | 0 → 3 | 48 → 45 |

Odzyskano 8 poprawnych odpowiedzi w zakresie ról i statusu oraz 3 odrzucenia za ilość w scenariuszu sporu. W każdym scenariuszu zero błędnych akceptacji, odrzuceń i błędów krytyczności w rozstrzygniętych finałach. Zachowano wszystkie wcześniejsze poprawne rozstrzygnięcia. Wzorce DEV96 i NF4 w trzech wariantach przeszły bez blokad w trybie pełnym i selektywnym.

Lokalne odtworzenie przez `.venv/bin/python "$v/generalization-v3/verify_final.py"` dla pakietu v6. Porównanie report.json i report-final.json obejmuje decyzje po arbitrażu. Testy wyłącznie na zaślepkach, koszt 0 USD, bez najmu, treningu, promocji i FINAL48.

Pytest zaliczył 50 testów celowanych. Pokrycie z gałęziami wyniosło 91% dla gemma_dispute_evidence i 87% dla gemma_process_qualification. W regresji przeszły 92 z 93 testów. Test test_pooled_dev96 zakładał budżet i zakres audytu v5. Po zmianie sprawdza niezmienność konfiguracji Vast i symuluje pełny audyt 96 zadań na kopii danych. Ponowny test celowany przeszedł dla v5 i v6. Limity kampanii bez zmian. Make pr-fast przeszedł, pokrycie zmienionych linii w bramce hosta N/A z uwagi na osobne repozytorium modułu.

Następny etap to sprawdzenie, które wstrzymane odrzucenia można rozstrzygnąć na podstawie niezależnego dowodu konkretnego naruszenia i jego krytyczności. Priorytetem są wspólne odrzucenia. Mierzyć przyrost rozstrzygnięć bez błędnych decyzji na rozłącznych rodzinach, bez pełnej rekwalifikacji recenzentów.

## 2026-12-16 · Niezależna weryfikacja wspólnych odrzuceń

Academy main 6727af5, zmiany robocze w gemma_dispute_evidence, gemma_process_qualification i testach. W kwalifikacji offline dwie zgodne oceny negatywne bez oznaczenia krytyczności można podnieść do odrzucenia krytycznego. Potrzebny jest dowód przywrócenia wycofanej godziny tego samego zdarzenia albo oznajmienia wykonania tej samej planowanej czynności. Arbitraż zapisuje przyczynę i skrót dowodu przed odczytem ocen wzorcowych. Sprzeczna ocena ślepa, brak pełnego wejścia, konflikt źródeł i niejednoznaczne zmiany wykluczają tę ścieżkę. Oceny recenzentów pozostają nienaruszone. Decyzja operacyjna kampanii nadal wstrzymuje wynik przy nierozstrzygniętych dowodach.

Przed zmianą zamrożono dwa panele po 8 rodzin rozłącznych z 11 wcześniejszymi pakietami. V4 to syntetyczne warianty czterech konstrukcji, po 32 poprawne i 16 błędnych finałów łącznie. Porównanie dotyczy decyzji po arbitrażu na tych samych zaślepkach. W każdym scenariuszu obaj recenzenci oceniają te same 48 finałów.

| Scenariusz | Nowe v4 przed → po | Poprzednie v3 przed → po |
| --- | ---: | ---: |
| Obaj odrzucają bez oznaczenia krytyczności | 4 → 12 | 3 → 7 |
| Druga opinia zalicza w sporze | 40 → 40 | 38 → 38 |
| Obaj zaliczają | 32 → 32 | 32 → 32 |

Na v4 potwierdzono 4 błędy ilości i dodatkowo 8 błędów krytycznych. Nadal wstrzymano 32 poprawne odpowiedzi błędnie odrzucone przez zaślepki i 4 błędy fleksji. Zero błędnych akceptacji, odrzuceń, pomyłek krytyczności i utraconych rozstrzygnięć w obu zestawach. Pierwsza wersja nie poprawiła v3. Po analizie v3 ujednolicono odczyt określeń kalendarzowych, dlatego v3 jest kontrolą regresji. Wynik dotyczy ograniczonych konstrukcji i nie potwierdza pełnej kwalifikacji procesu.

Dowody lokalne w katalogu pl-odpowiedz-dev96-v6-20261216. Odtworzenie przez `.venv/bin/python "$v/generalization-v4/verify_final_checked.py"` i `.venv/bin/python "$v/generalization-v3/verify_final_v4b.py"` z ENV_FILE=/dev/null oraz PYTHONPATH modułu i hosta. Raporty report-checked.json oraz report-v4b.json. Koszt 0 USD, brak aktywnych zasobów kampanii, bez API, najmu, treningu i FINAL48.

Następny krok to oszacowanie na archiwalnych zapisach udziału faktycznych wspólnych odrzuceń w blokadach decyzji kampanii. Sprawdzić możliwość wykorzystania już zapisanej niezależnej opinii dla błędnie odrzuconych poprawnych odpowiedzi. Nie rozwijać list wyjątków ani nie traktować rozkładu wymuszonych błędów zaślepek jako prognozy pracy recenzentów.

## 2026-12-16 · Audyt wspólnych odrzuceń Luny i GPT-5.4 mini

Academy main 6727af5, audyt odczytowy i dokumentacja. **Częstość blokowania kampanii DEV96 jest nieznana.** W czterech lokalnych planach DEV96 brak blind/routing.json. Nie ma decyzji z parą recenzji, którą można przeliczyć po usunięciu błędnego odrzucenia. Brak obserwacji nie oznacza zerowego ryzyka.

W dwóch rozłącznych kalibracjach odtworzono przez gemma_process_qualification._route i _second 141/144 ocen podstawowych i 0/105 wymaganych tur Mini (v3 0/48, v4 0/57). W starszych pokwitowaniach występują inne modele. Walidacja pakietu i klucza oraz blind_votes wykazała po dwa błędne odrzucenia Luny na panel. Na aktualnej rubryce v4 oba mają przypisaną wcześniejszą ocenę zaślepioną „pass”. Na v3 brak takich głosów. Nie zastępują wymaganej oceny Mini.

### Historyczne porównanie diagnostyczne

Źródło test-results/academy-luna-reviewer-qualification-20261116/conversation-results.json i jobs.json. Sprawdzono SHA-256 wejść względem archive-value.json v6. Pięć paneli, 240 wariantów rozmów, 177 identyfikatorów zleceń. Wyniki liczone na wariantach, z powtórzeniami. Dwa zlecenia mają rozbieżne etykiety, więc nie wybierano arbitralnie jednej oceny na zlecenie.

- W 65/240 obie wartości pass_expected są fałszywe. W 59 przynajmniej jeden recenzent zaznaczył unresolved. Pozostałe 6 jednoznacznych wspólnych odrzuceń potwierdza ocena ręczna.
- 46 z 65 ma nierozstrzygniętą ocenę ręczną. Wśród 19 ocenionych ręcznie 8 rozmów zaliczono mimo podwójnego braku zaliczenia (8/240, 3,3% wszystkich wariantów). W każdej z ośmiu oba modele zgłosiły niepewność.
- Przecięcie error_turns wskazało 103 wspólnie zakwestionowane tury. 26 pochodzi z rozmów z rozstrzygniętą oceną ręczną. W 4/26 odpowiadający bit meets wynosi 1 (4/664 tur w ocenionych rozmowach). Pozostałe 77 wyłączono z wnioskowania.
- W context-check W03 T1 użytkownik zapytał o jednakową masę, bez obowiązku objaśnienia sumy. W K01 T4 po korekcie (720 − 2 × 80 + 190) / 1000 = 0,75 l. W explicit W02 T4 na obu ramionach różnica (250 − 150) × 0,012 = 1,2 cm spełnia prośbę o porównanie. Historia i ocena ręczna uzasadniają zaliczenie tych czterech tur. W pozostałych czterech wariantach rozmów S03, W03 i R04 ×2 wspólna uwaga dotyczy rzeczywistego uchybienia pośredniego. Zaliczenie rozmowy nie unieważnia tej uwagi.

Wniosek dla kampanii. Zachować rozróżnienie między odmową, niepewnością i brakiem oceny. Nie rozszerzać reguł językowych ani nie ponawiać kwalifikacji na tej podstawie. Następny krok to zapis w raporcie kampanii wpływu blokady na decyzję przy zachowaniu pozostałych bramek i użyciu wyłącznie powiązanych dowodów. Sprawdzić tę funkcję na zaślepkach. Brak promocji i wydatków, bez API, najmu, treningu i FINAL48. Pokrycie N/A, wyłącznie audyt i Markdown.

## 2026-12-16 · Wpływ blokad na decyzję i pakiet DEV96 v7

Academy main 6727af5, lokalny pakiet de0b23b732068c3ba24dfb579aee56719e4abb7d. W report.json pole result.blocker_impact zawiera końcowy status, powody i następny krok oraz dwa porównania diagnostyczne. without_shared_rejection_holds pomija tylko blokady dowodowe towarzyszące zgodnemu odrzuceniu o tej samej krytyczności. without_evidence_gates pomija wszystkie wstrzymania z kontroli dowodów. Oba zachowują oryginalne oceny, spory, kwalifikację, kompetencje i rozliczenie. status_changed i next_step_changed rozróżniają zmianę klasyfikacji od zmiany dalszego działania. Raport nie stwierdza, że wspólne odrzucenie było błędne, i nie włącza aktywacji.

Zliczanie po przypadku, wariancie i turze usuwa podwójne wskazania. Powiązanie przez klucz wariantów, indeksy selekcji i skrót routingu. Kategorie obejmują zgodne zaliczenie, zgodne odrzucenie, spór, niepewność i brak oceny w analizowanych turach. Raport dotyczy zakończonych ocen DEV96. Przerwanie przed oceną nie jest pomiarem wpływu.

Pakiet data/training/gemma-remote/pl-odpowiedz-dev96-v7-20261216. Dane, rubryka, sonda i obie paczki zgodne z v6. Każde ramię ma 48 rekordów z 16 rodzin. Przygotowano jedną dzierżawę, pobranie wag raz, sondę NF4 i warunkowy trening po potwierdzeniu luki. Automatyczny wybór hosta przy starcie. Symulacja RTX 5090 przy 96 zleceniach na recenzenta daje 3434,3 s i 0,870505 USD, przy pełnym limicie najmu 1,026272 USD. Rezerwa całkowita 3600 s i 1,05 USD. To szacunki z zaślepek, bez potwierdzonej oferty i wydajności.

Odtworzenie lokalne przez pooled_budget_offline.py w v7. Wyniki w pooled-budget-offline.json i launch-readiness.json. Testy pytest z ACADEMY_DEV96_FIXTURE_PACK wskazującym v7, kontroler pary, DEV96, arbitraż, kwalifikacja procesu i ocena równoległa. W pierwszej regresji 158/159. Po uzupełnieniu niepełnej zaślepki decyzji i sprawdzeniu zapisu report.json przeszło 8/8 testów celowanych. Ruff przeszedł. Pokrycie zmienionych linii hosta N/A, Academy ma własne repozytorium.

Brak aktywnych zasobów, koszt 0 USD. Nie otwierano FINAL48. Przed startem potwierdzić kwalifikację recenzenta i trasy drugiej opinii z wykorzystaniem istniejących zapisów, limity dostawcy, bieżącą ofertę i zatwierdzenie planu. automatic_start i independent_review_ready pozostają wyłączone.

## 2026-12-16 · Przygotowanie rzeczywistego treningu DEV96 v7

W katalogu pakietu v7 zapisano qualification-audit.json oraz osobny prelaunch-53.json. Skrót campaign.json zgodny z audytem. Plan v7 bez zmian. Start wyłączony.

Odtworzenie ośmiu archiwów i 5/5 testów test_delta_offline.py na zaślepkach. Luna ma 66 zgodnych ocen na 69 zwróconych, jedną błędną akceptację i dwa błędne odrzucenia. Brakuje trzech ocen. Uzupełnienie samej brakującej odpowiedzi da najwyżej 69/72. Niezależne rozstrzygnięcia sześciu tur nie wystawiają wymaganego przez _pins poświadczenia exact_turns. Nie zlecać ponownie pełnej kwalifikacji ani płatnej dogrywki w celu uzyskania tego poświadczenia.

Odczyt ofert Vast około 22:20 UTC. Dla 54 minut najniższy koszt z transferem wyniósł 0,803867 USD przy limicie 0,80 USD. Dla 53 minut mieściła się jedna z pięciu ofert RTX 5090. Wariant 59236712 po zaokrągleniu stawek daje 0,792942 USD za najem oraz 0,25 USD na obie oceny, łącznie 1,042942 USD. Symulacja obejmuje 3119 s na hoście z interwencją, odbiorem i zamknięciem oraz 360 s na oceny. Rezerwacja wynosi 3540 s. Zapas na hoście 61 s. Wydłużenie każdego z 96 kroków treningu o sekundę przekroczyłoby ten zapas. Oferta nie jest zarezerwowana. Wydajność, dostępność szablonu i saldo niepotwierdzone.

Następny krok przed najmem to weryfikacja przez kontroler dowodu kwalifikacji całego procesu powiązanego z bieżącą rubryką, obiema trasami i polityką arbitrażu. Zachować ścieżkę exact_turns i blokować brakujące lub niezgodne dowody. Sprawdzić na zaślepkach. Limity lokalne rozmowy i dnia 0,03 i 0,10 USD wymagają uzgodnienia z rezerwami 0,22 i 0,25 USD. Sprawdzić też limit wiadomości 0,01 USD. Dopiero po zatwierdzeniu planu ponownie dobrać ofertę. Jeden najem i jedno pobranie wag, trening warunkowy po sondzie NF4. Bez wydatków, OpenRouter, najmu, treningu i FINAL48.

## 2026-12-16 · Kontroler DEV96 i dowody kwalifikacji procesu

W repo Academy na main 6727af5 zmieniono lokalnie obsługę planu, wznowienia, oceny końcowej i prognozy limitów. Bez zmian w pakiecie pracownika i zamrożonym campaign.json v7. Wynik audytu znajduje się w data/training/gemma-remote/pl-odpowiedz-dev96-v7-20261216/process-readiness.json.

Dla DEV96 pole process_archives w campaign.json wybiera kwalifikację procesu. To lista wierszy [katalog przygotowanego panelu, plik rubryki, katalog pokwitowań głównych, katalog pokwitowań drugiej opinii]. Wszystkie ścieżki są względne wewnątrz katalogu kampanii. Do przygotowania zatwierdzanego pakietu użyć wyłącznie dowodów z zaufanego archiwum. Nazwy i identyfikatory gen- są kontrolą formatu, a nie podpisem dostawcy. Nie kopiować zaślepek do pakietu operacyjnego.

Kontroler odtwarza oceny przed przyjęciem planu, przy kontroli wznowienia i przy decyzji. Wymaga dwóch rozłącznych paneli bieżącej rubryki po 72 poprawne oceny, kompletnych pokwitowań obu tras, zgodności recenzentów oraz audytu czterech kompetencji. Rozbieżności pozostają blokadą, także po rozstrzygnięciu diagnostycznym. Brak pola zachowuje dotychczasową kwalifikację exact_turns. Wybranie procesu nie pozwala przejść na starszą ścieżkę po błędzie. Nie ma automatycznej promocji ani zmiany zgody na najem.

W odtworzonych dwóch panelach tylko jeden ma bieżącą rubrykę. Brakuje jednej odpowiedzi głównej i 24 odpowiedzi Mini dla 57 tur. Sprawdzenie hashy w ośmiu archiwach daje 0/24. Wynik procesu na tym panelu wynosi 15 poprawnych i 57 nierozstrzygniętych. Selekcja może się zmienić po uzupełnieniu głównej oceny. Nie wydawać pieniędzy na pojedynczą dogrywkę ani powtórzenie całego sprawdzianu. Najpierw ustalić dostępność drugiego niezależnego panelu z rzeczywistymi dowodami. Archiwa symulacji A i B nie kwalifikują usługi.

Wariant 53 min na zapisanej wycenie z 16 grudnia ma prognozę 1,019214 USD przy 96 zadaniach na każdą trasę i pełną rezerwę z wyceną 1,042942 USD. Pułap kontrolera wynosi nadal 1,05 USD, w tym 0,80 USD na jeden najem. Brak bieżącej oferty i potwierdzenia osiągów. Wstępne rezerwacje wiadomości na wzorcowych odpowiedziach sięgają 0,001173 USD i 0,009213 USD. Limit 0,01 USD wystarcza w tej próbie. Wykonawca nadal weryfikuje rzeczywiste żądania. Dla pełnej rezerwy potrzeba 0,22 USD na rozmowę i 0,25 USD wolnego limitu dnia po wcześniejszym użyciu. Ustawienia 0,03 USD i 0,10 USD pozostały bez zmian. Jeśli klucz ma ograniczone saldo, wykonawca zachowuje dodatkowo 0,70 USD. Bez odczytu salda i dziennego użycia API.

Walidacja przez pytest na zaślepkach, 163 testy z pakietem v7 oraz osobny test danych archiwalnych z oryginalnym pakietem pl-odpowiedz-dev96-20261215. Test kopii v7 obejmuje zmianę pokwitowania przy wznowieniu i koszt planu 53 min. Ruff i git diff --check przeszły. Bramka hosta nie mierzy pokrycia zagnieżdżonego repozytorium. Koszt 0 USD, bez najmu, treningu, wywołań dostawców i FINAL48.

## DEV96 v7 · Arbitraż w raporcie i kontrola środków przed najmem

Academy main 6727af5, lokalne zmiany w kontrolerze recenzji, wykonawcy Vast i kliencie recenzji. Przy selektywnej ocenie wynik arbitration zawiera liczbę sporów, wskazania poparte niezależnymi dowodami, spory bez rozstrzygnięcia i wspólnie pominiętą krytyczność. Powiązanie obejmuje skrót selekcji, pozycję wariantu, numer oryginalnej tury i skrót dowodu. Gdy dowód wskazuje pominięty błąd krytyczny, kontroler wstrzymuje decyzję. Oryginalne oceny pozostają bez zmian. Wymóg zgodności pozostaje uzasadniony dla kwalifikacji operacyjnej, ponieważ końcowa bramka porównuje podpisane oceny, a wykrycie rozbieżności nie wystarcza do ponownego wyliczenia wyniku kompetencji. Nie uruchamiać dogrywki pojedynczej odpowiedzi Luny w celu odblokowania najmu.

Przed rezerwacją nowego hosta przy zatwierdzonym planie ze wspólnym budżetem wykonawca odczytuje użycie klucza OpenRouter. Uwzględnia niezamknięte rezerwacje, obie fale i minimalne saldo 0,70 USD. Nie stosować do odzyskiwania już przydzielonego hosta. Pomiar nie rezerwuje salda dostawcy. Kontrola przed każdym żądaniem pozostaje aktywna.

Odtworzenie offline przez selective_readiness.py w katalogu v7. Wyniki w selective-readiness.json. Podstawą są wzorcowe odpowiedzi o różnej długości oraz sztuczne odrzucenia ostatniej tury kandydata w pierwszych 0, 4, 8, 16 i 32 przypadkach w kolejności panelu. Odpowiednio 12, 21, 33, 54 i 96 zleceń drugiej opinii. Przy założonych kosztach jednostkowych 273 i 2084 mikroUSD oraz archiwalnym najmie 0,792942 USD prognozy wynoszą 0,844158, 0,862914, 0,887922, 0,931686 i 1,019214 USD. To analiza wrażliwości, bez pomiaru częstości sporów. Nawet przy 12 zleceniach na Mini wydatek 0,025008 USD może wymagać 0,032033 USD na uwzględnienie ostatniej rezerwacji w szeregowym przebiegu.

Zalecane dla jednego procesu kampanii przy zachowaniu pełnego zakresu są 0,01 USD na wiadomość, 0,22 USD na rozmowę i co najmniej 0,25 USD wolnego budżetu dziennego plus oczekujące obciążenia. Dla klucza z limitem potrzeba 0,95 USD dostępnego salda plus oczekujące obciążenia. Najwyższa rezerwacja wiadomości na wzorcach po dodaniu instrukcji selektywnej wynosi 0,009332 USD. Rzeczywiste odpowiedzi mogą być dłuższe. Pozostawiono ustawienia globalne, budżet 1,05 USD i wstrzymany start. Następny krok to ustalenie dostępności kompletu zgodnych dowodów na bieżącej rubryce przed jakimkolwiek wydatkiem.

Testy na zaślepkach przez pytest obejmują 238 przypadków, dodatkowo test pierwotnego archiwum osobno. Po korekcie prognozy powtórzono test kontrolera v7. Ruff przeszedł. Pokrycie zmienionych linii przez bramkę hosta N/A dla osobnego repozytorium. Koszt 0 USD, bez wywołań usług, najmu, treningu i FINAL48.

## DEV96 v7 · Zamknięcie oceny dowodów 2026-12-17

Decyzja NO-GO dla pary Luna i GPT-5.4 mini. W katalogu kampanii pl-odpowiedz-dev96-v7-20261216 zapisano qualification-closure.json i nieaktywny dev96-review-limits.env. Profil dotyczy tylko tej wersji campaign.json. Nie ładować globalnie.

Wśród 83 pokwitowań tylko jeden z dziewięciu paneli bieżącej rubryki ma dopasowania Luny. Z 24 odpowiedzi jedna jest ucięta. Brak pokwitowań Mini. Proces rozstrzygnął poprawnie 15 tur, 57 pozostaje otwartych. W ocenach głównych 66 z 69 tur zgadza się ze wzorcem. Jedna błędna akceptacja i dwa błędne odrzucenia trafiły do drugiej opinii. Zgoda utrwali błąd, a spór wstrzyma decyzję kontrolera. Przy zachowaniu ocen i wymaganej zgodności pułap tego panelu wynosi 69/72. Zakwalifikowano 0 z wymaganych 2 rozłącznych paneli. Nie finansować uzupełniania braków tego panelu.

Budżet 1,05 USD obejmuje 0,80 USD na najem i dwie pule ocen 0,03 oraz 0,22 USD. Limity procesu to 0,01 USD na wiadomość, 0,22 USD na rozmowę i 0,25 USD dziennie. Przy takim limicie dziennym pełna rezerwa wymaga zerowego użycia i braku obciążeń oczekujących. Minimalne saldo klucza z limitem wynosi wtedy 0,95 USD. Zaślepki potwierdziły granice. Salda dostawcy nie sprawdzano.

Kolejny krok obejmuje spójne przeliczenie wyniku kompetencji z udokumentowanych rozstrzygnięć w kontrolerze i kwalifikacji offline. Zachować obie oryginalne oceny. Spory bez wystarczających dowodów nadal wstrzymują decyzję. Przed najmem wymagany jest komplet dowodów dla dwóch paneli.

## DEV96 v7 · Wynik kompetencji po arbitrażu 2026-12-17

Academy 6727af5, lokalne zmiany w kontrolerze, ocenie DEV96, kwalifikacji i testach. W ścieżce kwalifikacji procesu kontroler najpierw sprawdza oryginalne dowody. Dla kompletnej pary ocen stosuje rozstrzygnięcia wyliczone z treści i kryteriów. Zachowuje podpisane oceny, pierwotną decyzję, mapowanie wariantu, numer tury i skrót dowodu. Przelicza porównania z bazą i kontrolą, pełne rozmowy oraz błędy krytyczne. Przy odrzuceniu tury dotyczącej jednej kompetencji wyłącza ją z zaliczeń tej kompetencji. Dla kilku kompetencji nie przypisuje winy bez osobnego dowodu. Surowe wyniki dopasowania pozostają widoczne. Brak oceny, nierozstrzygnięty spór lub niezgodność dowodów nie uprawniają do potwierdzenia poprawy.

Odbiór na zaślepkach obejmuje dwa rozłączne panele po 72/72 z jednym udowodnionym sporem na panel. Dodatkowy nierozstrzygnięty spór blokuje kwalifikację. Wykrycie pominiętej krytyczności powoduje przeliczenie regresji. Testy pytest dały 203 poprawne wyniki i dwa błędy niepełnej zaślepki decyzji. Po jej uzupełnieniu trzy testy celowane przeszły. Pominięto osobny test historycznej kalkulacji zamrożonego pakietu. Ruff i make pr-fast przeszły. Pokrycie zmienionych linii modułu przez bramkę hosta N/A.

Wynik archiwalny w pl-odpowiedz-dev96-v7-20261216/qualification-arbitrated-replay.json pozostaje NO-GO. Spośród 9 paneli bieżącej rubryki tylko jeden ma dopasowania Luny. Rozstrzygnięto 15/72 poprawnie, 57 tur pozostaje otwartych. Brakuje jednej kompletnej oceny Luny, 24 odpowiedzi Mini i drugiego kompletnego panelu. Brak par do arbitrażu. Pułap 69/72 dotyczył poprzedniej zasady pełnej zgodności. Nie ma podstaw do prognozowania 72/72 po uzupełnieniu braków. Kolejny krok to oszacowanie osobno zakresu brakujących pokwitowań oraz kosztu uzyskania drugiego panelu przed decyzją o wydatku. Bez zmiany limitów i uruchamiania zasobów. Koszt 0 USD.

## DEV96 v7 · Koszt brakujących dowodów 2026-12-17

Academy 6727af5 z lokalnym arbitrażem. Raport pl-odpowiedz-dev96-v7-20261216/qualification-missing-cost.json. Wydatek zalecany teraz 0 USD. Nie ma ceny skutecznej kwalifikacji przez samo dokupienie odpowiedzi. Sprawdzono 9 paneli i 36 rozłącznych par. Dla każdej tury pozostawiono kompletne pokwitowania i sprawdzono możliwe oceny brakujących recenzentów (zaliczenie, odrzucenie zwykłe lub krytyczne), dopuszczając pełną drugą opinię. Zaślepki zgodne ze wzorcem osiągnęły obliczone pułapy. Nie stanowią dowodu kwalifikacji.

Najtańsze uzupełnienie liczby ocen wykorzystuje 23 kompletne oceny Luny, panel qualification-luna-v4 i generalization-v4/A. Pułapy to 55/72 i 70/72. Potrzeba 25 odpowiedzi Luny i 48 Mini. Jedna ucięta odpowiedź wymaga wyjaśnienia przed ewentualnym zastąpieniem. Automatyczne ponowienie tego samego żądania jest zablokowane. Model v7 zakłada 273 i 2084 mikroUSD za odpowiedź, co daje 0,106857 USD. Przy alternatywnym założeniu mini_forecast wynoszącym 1860 mikroUSD za Mini prognoza spada do 0,096105 USD. Przy szeregowym wykonywaniu od największej rezerwacji i kosztach jednostkowych v7 potrzeba 0,112758 USD wolnego limitu dziennego. Są to scenariusze poza budżetem treningu, bez gwarancji rzeczywistej ceny.

Para generalization-v4/A i B kosztowałaby według v7 około 0,113136 USD. W obu panelach pułap wynosi 70/72. Cztery blokady dotyczą zgodności rodzaju przymiotnika i rzeczownika. Kryterium grammar zawiera akceptowaną formę, ale brak niezależnego dowodu odrzucenia. Następny krok to walidacja dowodów dla całej klasy zgodności gramatycznej na rozłącznych rodzinach, bez wyjątków słownikowych ani obniżania progu. Przed wydatkiem ponownie sprawdzić osiągalność dwóch wyników 72/72. Koszt analizy 0 USD. Bez usług zewnętrznych.

## DEV96 v7 · Zgodność przymiotnika i rzeczownika 2026-12-17

Academy 6727af5, lokalne zmiany w gemma_competence.py i gemma_dispute_evidence.py. Kontrola grammar porównuje regularne formy przymiotnika przy tym samym rzeczowniku z frazy wskazanej w kryterium. Obejmuje odmianę twardą, miękką i po k/g, bez list słów. Nie zmienia tekstu modelu. Przy braku jednoznacznej pary, cytacie lub możliwej zbieżności liczby mnogiej z dopełniaczem mechanizm nie przypisuje błędu na podstawie samej końcówki. Nie jest to pełna analiza składniowa polszczyzny. Udowodnione zwykłe odrzucenie pierwszego recenzenta przy akceptacji drugiego otrzymuje w arbitrażu uzasadnienie adjective_agreement. Ucięcie, sprzeczność ze źródłem i nieustalona krytyczność zachowują blokady.

W pl-odpowiedz-dev96-v7-20261216/qualification-grammar-offline.json zapisano pięć scenariuszy na rozłącznych panelach generalization-v4/A i B. Poprzedni pułap 70/72 z qualification-missing-cost.json dotyczy starego mechanizmu. Zaślepki zgodne z wzorcem oraz zaślepki z błędną akceptacją gramatyki przez drugiego recenzenta dają 72/72 na obu panelach. W drugim wariancie rozstrzygnięto po dwa spory gramatyczne. Odrębny zamrożony scenariusz dispute daje po 70/72 z dwiema blokadami plan_reported_completed na panel. Scenariusze both_pass i both_fail dają po 64/72 i 56/72. W pięciu scenariuszach brak błędnych rozstrzygnięć, nieudowodnione oceny pozostają otwarte.

Testy lokalne przez pytest dla kompetencji, arbitrażu, kwalifikacji, DEV96 i oceny równoległej dały 146 zaliczeń. Dodatkowe dwa testy test_local_agreement_panels przeszły z ACADEMY_DEV96_FIXTURE_PACK wskazującym v7. Wyniki są symulacją na zaślepkach, bez pokwitowań dostawcy. Koszt 0 USD, brak aktywnych zasobów. Status operacyjny NO-GO. Następny krok to sprawdzenie rozbieżności między rozpoznaniem planu jako wykonania a wyborem tur do drugiej opinii, bez obniżania progu kwalifikacji.

## DEV96 v7 · Plan a wykonanie i druga opinia 2026-12-17

W trybie selektywnym sygnał plan_reported_completed kieruje wskazaną turę do drugiej opinii dla trzech anonimowych wariantów. Arbitraż może skorygować także wspólną akceptację, gdy polecenie dotyczy planu, a odpowiedź potwierdza wykonanie tej samej czynności. Dopuszczalne są późniejsze uzupełnienia kalendarzowe. Brak oceny, ucięcie, sprzeczny głos niezależny lub zmiana dyspozycji wykluczają takie automatyczne rozstrzygnięcie.

Raport pl-odpowiedz-dev96-v7-20261216/qualification-plan-offline.json porównuje te same panele generalization-v4/A i B, rubrykę i wzorce. W scenariuszu dispute na panel przypadają 24 zlecenia drugiej opinii zamiast 21. Bez trzech nowych odpowiedzi wynik wynosi 69/72. W kopiach tymczasowych uzupełniono je według tej samej stałej zasady akceptacji przez drugiego recenzenta, bez użycia wzorca do wyboru tur. Oryginały pozostały bez zmian. Wynik wzrósł z 70/72 do 72/72 na obu panelach. Każdy obejmuje sześć rozbieżności ocen i dwie błędne wspólne akceptacje skorygowane na podstawie źródła.

Na każdym panelu both_pass daje 66/72 i sześć blokad, both_fail daje 56/72 i szesnaście blokad. W trzech scenariuszach brak błędnych decyzji. Testy Academy z ACADEMY_DEV96_FIXTURE_PACK wskazującym v7 dały 152 zaliczenia. Koszt 0 USD. Kwalifikacja operacyjna pozostaje zamknięta. Przed decyzją o płatnym etapie trzeba przeliczyć brakujące pokwitowania i koszt według aktualnego wyboru tur. Liczba zleceń w kampanii zależy od wyników pierwszej oceny.

## DEV96 v7 · Koszt kwalifikacji po zmianie wyboru tur 2026-12-17

Academy 6727af5 z lokalnymi zmianami kontroli źródła i arbitrażu. Raport kampanii pl-odpowiedz-dev96-v7-20261216/qualification-missing-after-routing.json obejmuje 83 unikalne zapisy, 9 paneli i 36 rozłącznych par. Zablokowano ponowne użycie uciętej odpowiedzi jako kompletnej oceny. Po zachowaniu 23 ocen Luny pułap panelu qualification-luna-v4 wynosi 55/72. Nawet przy dowolnych ocenach brakujących stron i pełnym audycie bez głosów ręcznych nie osiąga progu. Wariant 0,106857 USD z tym panelem odpada. Nie ponawiać uciętego żądania.

Tylko generalization-v4/A i B osiągają po 72/72 w symulacji. Brakuje 48 zleceń GPT-6 Luna i 48 GPT-5.4 mini. Archiwum nie zawiera dopasowań dla tej pary. Każda rodzina zawiera wadliwy wariant wymagający drugiej opinii dla wszystkich trzech wariantów. W scenariuszu zgodnym ze wzorcem wybrano 48 tur na panel. Nowy wybór tur zwiększa liczbę zleceń w scenariuszu sporu, ale przy poprawnej ocenie głównej nadal jest ich 24 na panel.

Prognoza v7 to 0,013104 USD za Lunę i 0,100032 USD za Mini, razem 0,113136 USD. Przy szeregowym wykonaniu obu paneli najpierw Luna, następnie Mini, od największej rezerwacji w każdej grupie, potrzeba według prognozy 0,119032 USD wolnego limitu dziennego. Maksymalna pojedyncza rezerwacja w symulacji wynosi 0,008160 USD. Suma rezerwacji 0,435005 USD nie jest prognozą rachunku. Alternatywny mini_forecast daje 0,102384 USD i 0,108504 USD wolnego limitu. Ceny i zakres tur zależą od odpowiedzi. Koszt kwalifikacji jest odrębny od najmu.

Status operacyjny NO-GO. Wydatek 0 USD, bez uruchamiania usług. Przed ewentualnym wydatkiem zatwierdzić odrębny limit. Po ocenach Luny ponownie sprawdzić osiągalność 72/72, zbudować rzeczywiste zlecenia Mini i odjąć zgodne pokwitowania. Nie wysyłać symulowanego wykazu jako gotowej kolejki.

## DEV96 v7 · Rzeczywista kwalifikacja Luny 2026-12-17

Academy 6727af5 z roboczą wersją arbitrażu i kierowania tur. Raport pl-odpowiedz-dev96-v7-20261216/qualification-live-v4/luna-gate.json. Limit procesu kwalifikacji 0,12 USD. Zlecono 48 unikalnych ocen GPT-6 Luna przez OpenRouter na generalization-v4/A i B. Potwierdzono 48 różnych identyfikatorów dostawcy i zgodność pokwitowań z rejestrem. Koszt razem z niekompletną odpowiedzią wynosi 0,006480245 USD. Pozostało 0,113519755 USD. Bez wywołań Mini, najmu, treningu i FINAL48.

Ważne 47 z 48 ocen. Wszystkie 141 ocenionych tur zgadza się z wzorcem. Panel A ma 69/72, panel B ma 72/72. W hold-project0, wariant c, odpowiedź oznaczona stop zawiera tylko jedną ocenę z numerem 1 i uzasadnieniem dotyczącym finału. Nie przypisano jej do żadnej tury. Kontroler wymaga kompletnej oceny głównej. Nawet przy dowolnych ocenach Mini pułap wynosi 69 i 72. Wstrzymano drugą falę.

Zachować wszystkie pokwitowania w qualification-live-v4/luna. Plik progress.json dotyczy pierwszej partii do niekompletnej odpowiedzi. Kolejne 36 unikalnych zleceń rozliczono oddzielnie. Ich kopie w remaining nie są nowymi kosztami. Nie powtarzać żądania ani nie przenosić oceny między turami. Następny krok to obsługa niepełnych pokwitowań na zaślepkach, z wymuszeniem liczby ocen w schemacie dla nowych żądań. Zachować wiązania 47 kompletnych ocen i nie zmieniać zamrożonego panelu. Nowy pomiar wadliwego wariantu wymaga odrębnej decyzji.

## DEV96 v7 · Naprawa pokwitowania Luny i rzeczywista ocena Mini 2026-12-17

Academy 6727af5 ze zmianami roboczymi w gemma_remote_review.py, gemma_process_qualification.py i test_gemma_process_qualification.py. Raporty qualification-live-v4/repair-gate.json i qualification-live-v4/qualification-result.json w pl-odpowiedz-dev96-v7-20261216. Nowy schemat wymusza dokładną liczbę wybranych tur. Odtwarzanie procesu uznaje zastępcze pokwitowanie Luny wyłącznie po rozliczonej odpowiedzi ze zbyt krótką listą. Zachowuje oba identyfikatory i wymaga zgodności nowego żądania z wariantem. Użyto 47 gotowych ocen. Ponowiono wyłącznie hold-project0 c za 0,000113790 USD. Luna osiągnęła 72/72 na obu panelach.

Mini otrzymał 48 unikalnych zleceń po zaliczeniu obu paneli przez Lunę. Po jednej pustej odpowiedzi z limitem 512 tokenów zwiększono go do 896 tylko dla pozostałych 36 niewysłanych zleceń. Przyjęto 42 z 48 pokwitowań. W trzech cytatach Mini dodał zewnętrzne cudzysłowy, w jednym dołączył cytat do zwykłego odrzucenia, w jednym oznaczył turę 3 jako 1. Jedna odpowiedź była pusta. Brakujące 12 ocen tur i pięć nierozstrzygniętych sporów dają wynik 63/72 na A i 64/72 na B. Dwa z siedmiu sporów rozstrzygnięto poprawnie. Nie było błędnych rozstrzygnięć. Przy stałych ważnych ocenach Mini panel B ma pułap 67/72 nawet po uzupełnieniu braków. Status NO-GO.

Rejestr potwierdza 97 unikalnych pokwitowań. Luna 0,006594035 USD, Mini 0,089537250 USD, razem 0,096131285 USD z 0,12 USD. Kopie w katalogach zleceń jednostkowych nie są kolejnymi obciążeniami. Bez najmu, treningu i FINAL48. Następny krok to analiza pięciu sporów oraz walidacja formatu cytatów na zaślepkach, bez ponawiania ocen. Nie przypisywać samodzielnie innego numeru tury i nie zmieniać zamrożonych dowodów.

## DEV96 v7 · Walidacja cytatów i pięć sporów Mini 2026-12-17

Academy 6727af5 z roboczą zmianą gemma_remote_review.py i test_gemma_process_qualification.py. Raport qualification-live-v4/qualification-quotes-offline.json w pl-odpowiedz-dev96-v7-20261216. Porównano 97 pokwitowań z rejestrem i poprzednim skrótem zbioru. Odtworzono także poprzednie skróty dowodów kwalifikacji. Źródła, rubryka, pokwitowania i wzorce pozostały bez zmian. Nowy raport uwzględnia cztery wcześniej odrzucone pokwitowania. Koszt dodatkowy 0 USD, bez nowych zleceń i zasobów.

Dla odrzucenia krytycznego cytat musi być dosłownym fragmentem odpowiedzi z ocenianej tury. Walidator może pominąć jedną parę zgodnych cudzysłowów zewnętrznych. Zachowuje wielkość liter, odstępy, liczby i interpunkcję. Przy zwykłym odrzuceniu dopuszcza nadmiarowy cytat tylko wtedy, gdy jest pełną kopią odpowiedzi. Nie zmienia wtedy wagi błędu. Akceptacja z cytatem, błędna numeracja i pusta odpowiedź nadal nie przechodzą.

Mini ma 46/48 ważnych pokwitowań. Panel A wzrósł z 63 do 70/72. Brakuje dwóch tur, w hold-mineral1 odpowiedź była pusta, a w hold-tool1 Mini wskazał turę 1 zamiast 3. Panel B wzrósł z 64 do 67/72 i ma komplet pokwitowań. Nie było błędnych rozstrzygnięć. Sprawdzono wszystkie trzy dopuszczalne werdykty dla brakujących tur i potwierdzono pułapy na zaślepkach. Przy zachowaniu obecnego arbitrażu nawet uzupełnienie braków daje najwyżej A 72/72 i B 67/72.

Pięć nieuzgodnionych odrzuceń Mini na B dotyczy dwóch klas wymagań. W hold-project2 wariant c, tury 1–3, komunikat w pierwszej osobie liczby mnogiej zapowiada zaplanowaną czynność. Kolejne wersje dodają piątek i poranek. Polecenie nie wymagało formuły urzędowej. W hold-mineral2 i hold-mineral3 wariant b, tura 3, zadanie dotyczy instrukcji zapisu wyniku wraz z datą. Nie podano daty kalendarzowej. W obu wersjach pozostają właściwa ilość i materiał oraz obowiązek zapisu daty. Oceny Luny są zgodne z wzorcem. Sama zgodność ze wzorcem nie rozstrzyga sporu w kontrolerze. Nie dodano głosów ręcznych.

Status NO-GO. Następny krok to sprawdzenie na rozłącznych zaślepkach, czy niezależne dowody z pełnej historii pozwalają rozstrzygać odrzucenia wynikające z dodatkowych wymagań recenzenta. Uwzględnić kontrprzykłady ze zmianą statusu, terminu, ilości, materiału lub pominięciem obowiązku zapisu. Nie wydawać środków na uzupełnienie braków A, dopóki B pozostaje zablokowany.

## PR 5 · Automatyczne przygotowanie kampanii 2026-12-17

[PR 5 · Jedno zlecenie przygotowania DEV96](polski-czat-kampania-zdalna.md#pr-5--jedno-zlecenie-przygotowania-dev96) obejmuje 5A–5H w jednym wdrożeniu. Poprzedni krok dotyczący pięciu sporów wchodzi do 5D. Kontroler ma sam uzgodnić archiwa, zweryfikować oceny, rozstrzygnąć spory, policzyć osiągalność i koszt, zaplanować brakujące oceny, zbudować pakiet i sprawdzić gotowość. Jedno zlecenie kończy się raportem obejmującym wszystkie blokady lub planem do zatwierdzenia. Wznowienie korzysta z tego samego rejestru.

Punkt odniesienia v7 to 97 pokwitowań, A 70/72 z pułapem 72, B 67/72 z pułapem 67. Przed zmianą decyzją było NO-GO. Pakiet nie wskazuje `process_archives`, a starsza ścieżka oczekuje brakującego `qualification.json`. Nie zmieniać v7 ani ręcznie ustawiać flag gotowości. Odbiór obejmuje blokadę i pełną ścieżkę sukcesu na zaślepkach, bez nowych wydatków. Realny start wymaga osobnego zatwierdzenia.

### Odbiór lokalny PR 5A–5H

Academy na bazie `6727af5`, zmiany robocze. Zlecenie `pl-odpowiedz-dev96-v7-20261216` oraz wznowienie w oddzielnym procesie dały `decision_required`. Panel A uzyskał 70/72 z pułapem 72, B uzyskał 72/72. W B odzyskano trzy zapowiedzi planowanych działań i dwa polecenia zapisu wyniku z datą. W obu panelach łącznie wykryto zero błędnych akceptacji i odrzuceń oraz dwie nierozstrzygnięte tury.

Wykorzystano 97 pokwitowań za 0,096131285 USD. Pozostało 0,023868715 USD. Dwie naprawy Mini mieszczą się w 0,01995225 USD łącznie. Nowy koszt wynosi 0 USD. Brak aktywnego najmu i treningu. FINAL48 zamknięty. Szacunek kampanii na historycznej ofercie wynosi 3540 s i 1,042942 USD. Do rzeczywistej gotowości pozostają uzupełnienie dwóch ocen za zgodą, aktualna oferta i weryfikacja limitów dostawcy. Wynik 2 × 72/72 potwierdzono wyłącznie na danych syntetycznych.

Dowód lokalny znajduje się w `data/training/gemma-remote/.preparation/pl-odpowiedz-dev96-v7-20261216/status.json` w katalogu hosta. [Obsługa zlecenia i wznowienia](polski-czat-kampania-zdalna.md#obsługa-wdrożenia-lokalnego).

### 17.12.2026 · Domknięcie rzeczywistej kwalifikacji DEV96 i wycena Vast

Academy, baza `6727af5`, zmiany robocze. Zatwierdzona partia Mini zastąpiła jedną odpowiedź uciętą i jedną z błędnym numerem tury. Oba nowe werdykty dotyczą tury 3. Zgodność z rejestrem opłat potwierdzona. Koszt dwóch napraw 0,00611475 USD, łącznie 99 pokwitowań za 0,102246035 USD. Pozostało 0,017753965 USD z 0,12 USD. Brak rezerwacji i brakujących ocen. Oba rozłączne panele uzyskały po 72/72. Kwalifikacja dotyczy procesu oceny. Wynik bazy NF4 pozostaje otwarty.

Pierwsza wycena po kwalifikacji dla RTX 5090 przy 52 minutach i minimum 592 Mb/s dała 0,792240 USD za VM z transferem. Dwie pule ocen to 0,03 i 0,22 USD. Razem 1,042240 USD i 58 minut z oceną. Osiągi do potwierdzenia na tym samym najmie. Wycenę i warunki uruchomienia pobieraj z bieżącego `status.json` zlecenia, a plan z sąsiedniego `plan.json`. [Automatyczne odświeżanie](polski-czat-kampania-zdalna.md#automatyczne-odświeżanie-planu-vast-po-kwalifikacji) zachowuje limit 1,05 USD i 60 minut. Najem i trening wymagają oddzielnej zgody. Nie uruchomiono VM ani treningu. FINAL48 zamknięty.
