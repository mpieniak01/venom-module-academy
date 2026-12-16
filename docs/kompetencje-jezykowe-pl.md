# Academy · kiedy doszkalać model w zakresie polszczyzny

15.12.2026 · Analiza i plan wdrożenia po PR 3G. [Roadmapa](roadmap-academy.md).

**Powtarzalny błąd językowy przy prawidłowym wejściu kierujemy do celowanego doszkolenia istniejącego modelu.** Jeden przykład wystarcza do zgłoszenia problemu. Do ustalenia zakresu nauki wykorzystujemy odpowiedzi z różnych rodzin rozmów. Nie budujemy słownika poprawek w kodzie, listy imion w instrukcji ani osobnego testu i cyklu treningowego dla każdego słowa.

## Co pokazały dotychczasowe próby

W próbie z jawnym rekordem pojawiło się „przy ladę”, a w surowych generacjach występowały błędy wołacza. W późniejszym porównaniu na sześciu rodzinach gotowe odpowiedzi osiągnęły 5/5 dla wołacza w obu wariantach i 15/15 dla odmiany miejsca po zmianie. Jednocześnie poprawne zastosowanie korekt spadło z 12/12 do 10/12, a zachowanie wcześniejszych ustaleń z 12/12 do 11/12. Model powierzył zadanie Marcinowi zamiast Marcie.

Te obserwacje pochodzą z różnych prób. Wynik gotowej odpowiedzi po obróbce nie rozstrzyga, co potrafi sama baza NF4. Poprawnie odmienione imię niewłaściwej osoby nadal oznacza błąd. Dlatego raport powinien osobno pokazać jakość języka i zgodność treści z dyspozycją.

## Jak rozpoznać właściwą kompetencję

| Obserwacja przy prawidłowym wejściu | Co sprawdzić w zapisanych odpowiedziach | Zakres nauki przy potwierdzeniu problemu |
|---|---|---|
| Model rozpoznaje adresatkę, ale myli formę w bezpośrednim zwrocie | Czy odróżnia „Olga wróciła”, „Olgo, proszę…” i „Przekaż Oldze…” w zadaniach wymagających tych form | Funkcja składniowa, przypadki i wołacz w naturalnych wiadomościach |
| Model myli granice imienia, zmienia jego zapis albo uznaje imię za nazwę rzeczy | Czy rozpoznaje tę samą osobę w różnych formach, także gdy nie trzeba nic odmieniać | Rozpoznawanie imion i nazw własnych w kontekście, zachowanie pisowni i tożsamości |
| Model oddaje zadanie innej osobie po zmianie terminu | Czy poprawna osoba była w aktywnym rekordzie oraz czy błąd występuje też przy określeniach „nadawca” i „odbiorca” | Zachowanie osób, ról i niezmienionych ustaleń po korekcie |
| Pojawia się „przy ladę”, „drucianią tacę” lub „w wtorek” | Czy ten sam mechanizm zawodzi przy innym słownictwie i szyku | Odpowiednio dobór przypadku po przyimku, zgodność przymiotnika z rzeczownikiem lub dobór formy przyimka |
| Model zmienia imię w zamówionym dosłownym cytacie | Czy rozróżnia tekst do skopiowania i tekst do samodzielnej redakcji | Zachowanie cytatu i zakresu instrukcji |

Jeżeli wejście zawiera złą osobę, najpierw naprawiamy przekazywanie stanu. Jeżeli poprawna generacja została zmieniona przez aplikację, usuwamy przyczynę w obróbce. Jeśli odpowiedź jest poprawną parafrazą, a zawodzi porównanie znak po znaku, poprawiamy ocenę. Dosłowności wymagamy jedynie w granicach wyraźnego polecenia. Brak danych do rozróżnienia przyczyny oznaczamy jako nierozstrzygnięty.

## Plan realizacji

### PR 4A · Klasyfikacja przed decyzją o treningu

1. Wykorzystać istniejące zapisy wejścia, surowej generacji i odpowiedzi końcowej. Dla każdej tury zapisać rodzinę, wymaganą umiejętność, miejsce powstania błędu i uzasadnienie. Ten sam błąd powielony przez podmianę imienia liczyć raz w obrębie rodziny.
2. Rozszerzyć ocenę w `gemma_vast_baseline.score`. Obecna reguła dwóch finałów różnych rodzin odbiegających od wzorca wykrywa rozbieżność. Sama nie określa, czy trzeba uczyć gramatyki. Uwzględnić też tury pośrednie. Wykorzystać ocenę według kryteriów i drugą opinię przy rozbieżności w ramach przyznanego budżetu.
3. Do wyboru danych wymagać powtarzalnej przyczyny po stronie modelu. Proponowany próg pilota to ten sam problem w co najmniej dwóch niezależnych rodzinach. Dwa różne błędy nie sumują się do jednej diagnozy. Gdy zapisy nie wystarczają, uzupełnić brakujące rozróżnienie w najbliższym planowym pomiarze.

**Odbiór na zaślepkach.** Poprawna parafraza, zła osoba, zła odmiana i zmiana wprowadzona po generacji prowadzą do odrębnych decyzji. Zmiana imienia w kopii zadania nie zwiększa liczby niezależnych rodzin.

### PR 4B · Dane uczące przenoszenia umiejętności

- Wybrać dominującą lukę według częstości, wpływu na użytkownika i kosztu poprawy. Sięgnąć najpierw po dopuszczone dane z archiwum. Grupować imiona według wzorców odmiany i funkcji w zdaniu. Uwzględnić formy nieodmienne, rzadziej spotykane imiona i polskie znaki. Liczba imion w słowniku nie jest miarą pokrycia.
- Łączyć dwa rodzaje przykładów. Ta sama osoba występuje w różnych funkcjach, a tę samą funkcję pełnią różne osoby. Zmieniać też temat, szyk, rejestr oraz miejsce korekty w rozmowie. Uczyć na poprawnych, pełnych odpowiedziach. Dołączyć przykłady, w których zapis trzeba zachować dosłownie.
- Oddzielić rodziny i bliskie warianty przed tworzeniem danych. Wydzielić do DEV imiona niewidziane w dostrajaniu oraz nowe konstrukcje zdań. Do nauki nie kopiować zamrożonych rozmów oceniających. Utrzymać przykłady chroniące wcześniej zaliczone kompetencje.

**Odbiór na zaślepkach.** Manifest pokazuje pokrycie zjawisk, pochodzenie danych, rozłączność rodzin i imion wybranych do oceny przeniesienia. Zestaw samych podmian imienia w jednym szablonie nie przechodzi odbioru.

### PR 4C · Sprawdzenie efektu i zakończenie

Porównać bazę, kontrolę i kandydata na wspólnym DEV. Kontrola i kandydat mają tego samego rodzica, porównywalną liczbę nadzorowanych tokenów i kroków. Zmianą jest udział danych dla rozpoznanej kompetencji. Zachować jedną kampanię, jedną VM i jeden zestaw wag. Przygotować wariant przed najmem. Gdy pomiar nie potwierdzi zaplanowanej luki, zakończyć kampanię bez treningu.

Raportować liczbę zaliczeń i liczbę okazji dla danej kompetencji, wynik na nowych imionach i konstrukcjach, poprawne role, retencję, korekty, dosłowność, pełne rozmowy, błędy krytyczne, czas i koszt. Osobno pokazać wynik surowy i końcowy. Przed startem ustalić wymagany przyrost i limit kosztu. Utrzymać dotychczasowe bramki produktu.

**Odbiór na zaślepkach.** Poprawa wyłącznie na znanych imionach, maskowanie błędu przez zamianę tekstu lub utrata wcześniej poprawnych ról blokują awans. Brak opłacalnego przyrostu kończy wariant. Nowy cykl wymaga nowej hipotezy o przyczynie. Nie rozszerzać listy wyjątków.

PR 4A–4C zaimplementowano lokalnie w module Academy. Testy automatyczne korzystają wyłącznie z zaślepek. Plan nie uruchamia najmu, treningu ani oceny płatnej. FINAL48 pozostaje zamknięty.

## Przepływ offline w Academy

Punktem wejścia jest moduł Pythona `venom_module_academy.training.scripts.academy.gemma_program`. Poniższe operacje działają na lokalnych artefaktach w katalogu operatora. Nie wywołują dostawcy. Polecenia podano względem katalogu Venoma z modułem w PYTHONPATH.

### 4A · Dowody

Dla próby NF4 ustawić w przypiętym `nf4/campaign.json` pola `decision="competence_v1"` i `target` równe celowi pary. Dotychczasowy pomiar dokładnego kopiowania pozostaje diagnostyką historyczną. Nie wystarczy do uruchomienia treningu w kampanii z próbą.

W panelu każda tura ma listę kryteriów w `criteria`. Na przykład jedna tura może wymagać jednocześnie zachowania wykonawcy i miejsca. Kody to `role`, `name`, `grammar`, `vocative`, `place`, `correction`, `retention`, `literal`, `message`. Każde kryterium zawiera `skill`, zweryfikowane `input_ok`, akceptowane fragmenty `accept` i opcjonalne dowody błędu `reject`. Kryterium `require` sprawdza dodatkowe wymagane elementy. Kryterium `literal` obsługuje zgodność całej odpowiedzi przez `exact` oraz osobne zdanie przez `sentence`. To lokalne kryteria oceny danej tury. Nie modyfikują odpowiedzi ani promptu modelu.

`gemma_vast_baseline.score` liczy zgodność ze wzorcem osobno od diagnozy. `competence.evidence` przypisuje przyczynę, rodzinę, numer tury i skróty dowodów. W bezpośrednim generatorze NF4 odpowiedź pochodzi z dekodera. Przy imporcie danych z obróbką dostarczyć również `raw_answer`. Bez niego ocena zakłada bezpośrednią generację. Błąd osoby w tej samej turze uniemożliwia przypisanie błędu odmiany tej osoby modelowi. Gdy brakuje jednoznacznego kryterium, można wykorzystać wcześniej zapisane zgodne opinie w `opinions[digest(tekst)][identyfikator_recenzenta]` o wartościach logicznych. Ich pochodzenie weryfikuje przygotowujący panel. Bez zgody dwóch ocen werdykt pozostaje otwarty. Nie ma dodatkowego wywołania płatnego recenzenta w trakcie najmu. Kwalifikowane recenzje kampanii pozostają osobnym etapem po zamknięciu VM.

### 4B · Przygotowanie przed najmem

```sh
PYTHONPATH="$PWD/modules/venom-module-academy:$PWD" .venv/bin/python -m venom_module_academy.training.scripts.academy.gemma_program --competence job.json --output focus.json
```

- Plik zadania zawiera ścieżki `measurement` (wcześniejszy wynik z polem `competence`), `archive` i `dev`, dodatnie całkowite `min_gain` i `max_microusd`. Opcjonalne `priorities` mapuje kompetencję na parę [wpływ, koszt]. Ranking mnoży liczbę niezależnych rodzin przez wpływ i dzieli przez koszt. Domyślne wagi są równe.
- DEV zawiera `id`, `family_id`, `turns`, `criteria`, `construction` i `new_names` (lista zarezerwowanych imion, pusta dla znanych). Rodziny oraz identyfikatory konstrukcji trzeba nadać przed podziałem. Bliskie kopie otrzymują wspólną rodzinę. Automatyczna kontrola korzysta z tych etykiet i nie rozpoznaje każdej parafrazy.
- Archiwum jest listą obiektów z polami `approved`, `source`, `skill`, `construction`, `names` (formy podstawowe), `role` i `record` zgodnym z formatem materiału Gemmy. Rekordy `general` zasilają kontrolę, wskazana kompetencja zasila kandydata, `protect` chroni wcześniejsze umiejętności, w tym dosłowność. Obie strony mają tę samą walidację. Nie włączać niezweryfikowanych danych ani materiałów oceniających.
- Wynik obejmuje manifest i źródła `focus-control.json`, `focus-candidate.json`. Przed przygotowaniem pary oba źródła wymagają osobnego zakodowania standardowym procesem Gemmy. W specyfikacji pary wskazać manifest jako `focus`, zachować ten sam DEV i określić tolerancję `max_supervised_token_difference`. Użyć tego samego modułu z `--dev-pilot spec.json --output pair.json`. Tryb czyta tylko podział DEV. Zmiana źródeł lub panelu unieważnia plan.

### 4C · Odczyt decyzji

Kontroler sprawdza cel próby, limit VM z dwiema rezerwami recenzji oraz ekspozycję przed utworzeniem VM. Nawet przy wcześniejszej diagnozie aktualna próba musi potwierdzić tę samą kompetencję. Po recenzjach `report.json → result.competence` zawiera liczniki surowe i końcowe, zaliczenia, okazje, pełne rozmowy, krytyczne błędy, przyrost wobec obu odniesień i koszt dodatkowego zaliczenia. Wszystkie konstrukcje DEV zarezerwowano poza treningiem. Nowe imiona stanowią podzbiór. Wymagany jest zadany przyrost liczby zaliczeń oraz dodatni przyrost na obu przekrojach względem każdego odniesienia. Koszt wstępny pozostaje oznaczony. Oczekujące rozliczenie blokuje rekomendację. Decyzja kompetencyjna może zatrzymać awans, nigdy samodzielnie aktywować modelu.

## Następna kampania · pełna odpowiedź po korekcie

**Cel to poprawna, gotowa do użycia odpowiedź po zmianie dyspozycji.** [Pakiet DEV96](../../../data/training/gemma-remote/pl-odpowiedz-dev96-20261215/README.md) obejmuje jedną parę kontrola–kandydat z zatwierdzonego archiwum.

| Zakres | Materiał do treningu i sprawdzenia |
|---|---|
| Korekty | Zmiana miejsca, terminu, przedmiotu lub odbiorcy po już uzgodnionym szkicu. Model stosuje najnowszą dyspozycję dla właściwego pola. |
| Retencja | Po zmianie model zachowuje wcześniejsze obowiązujące dane, w tym źródło, właściciela, ograniczenia i status. |
| Polska fleksja i składnia | Odmiana miejsca po przyimku, zgodność przymiotnika oraz wołacz w naturalnym zwrocie. Przenosić te same konstrukcje na nowe osoby i miejsca, łączyć je z korektą i zachowaniem celu wiadomości. |
| Gotowa wiadomość i wierność instrukcji | Właściwa perspektywa, odróżnienie planu od wykonania, zachowanie zleconego dosłownego zdania oraz wymagany format gotowej odpowiedzi. |

DEV96 obejmuje po osiem rodzin na każdy z czterech zakresów, łącznie 32 × 3 tury. Osobna sonda NF4 ma po dwie rodziny na zakres. Pakiet ma wspólne przykłady ochronne i walidację, jeden model bazowy oraz porównywalne kroki i nadzorowane tokeny w obu ramionach. Polecenie `--dev96-material job.json --output focus.json` przyjmuje `archive`, `dev`, `min_gain` i `max_microusd`. Dane koduje standardowa ścieżka Gemmy, a `--dev-pilot` sprawdza ekspozycję i przypina parę.

Kontroler obsługuje wspólny cel `dev96` i osobne liczniki czterech kompetencji. Sonda o kontrakcie `competence_dev96_v1` szuka konkretnej luki powtarzalnej w dwóch niezależnych rodzinach. Bez tej luki kampania kończy się po sondzie. DEV96 wymaga potwierdzenia tej samej luki w bazie oraz co najmniej dwóch dodatkowych zaliczeń w co najmniej dwóch rodzinach względem każdego odniesienia. Dla fleksji i ról wymagana jest także poprawa na zarezerwowanym imieniu. Utrata wcześniej zaliczonej tury w dowolnym zakresie, utrata kompletnej rozmowy, błąd krytyczny lub nierozstrzygnięte dowody zatrzymują kandydata. VM jest zamykana przed recenzjami i rozliczeniem.

Jako punkt wyjścia wycenić 48 aktualizacji na ramię, 3 MB danych i DEV96. W scenariuszu z wcześniejszą stawką RTX 4090, efektywnym 500 Mb/s i 90-minutowym limitem całego zadania planer daje około 74 minut i 0,68 USD z recenzjami. Praca modelu zajmuje około 50 z 68 minut VM. Dla tej kalkulacji przyjęto rezerwę najmu na 84 minuty oraz 6 minut po zwolnieniu hosta na obie recenzje. Pełna rezerwa kosztu wynosi około 0,81 USD. Przy tych samych założeniach wariant lokalny potrzebowałby 91 minut. To wycena scenariusza z większym zakresem. Gotowość wykonawcza, aktualna oferta i mierzone czasy pozostają do potwierdzenia przed najmem.

Jedna VM i jedno pobranie wag wystarczają na sondę, oba ramiona i generację. Przed uruchomieniem sprawdzić pełny harmonogram obejmujący 24 odpowiedzi sondy oraz 288 odpowiedzi DEV, kwalifikację recenzenta dla nowej rubryki i zgodność rezerwy czasowej z limitem kontrolera. Jeśli zakres przekracza zatwierdzony limit, dobór profilu lub dawki musi zachować szerokość oceny. FINAL48 jest poza tym etapem.
