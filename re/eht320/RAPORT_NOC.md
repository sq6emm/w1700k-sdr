# Raport z nocy 20/21.12.2026: EHT-320 z naszego firmware i malowanie widma payloadem

Wszystko jest **niezacommitowane** na gałęzi `tx-cw`, w katalogu `re/eht320/` (plus wcześniejsze zmiany w sterowniku: MCU_MSG, RX1, w1700k-mcu). Szczegóły są w `re/eht320/README.md`, przepis w `re/eht320/recipe.json`, a analizy agenta w `re/eht320/rx/findings.md`.

## Najważniejsze

**Widmo malowane payloadem działa na sprzęcie.** Jedna ramka EHT-320 (320 MHz, jeden symbol danych MCS9/MCS10) ma podnośne o zadanej mocy, z rozdzielczością 78 kHz.
- Kontrast między włączonymi a wyłączonymi paskami wynosi 11–14 dB. Ogranicza go szum TX w paśmie (EVM ok. −4 dB), a nie metoda.
- Kod kreskowy „SQ6EMM” (54 segmenty) odczytuje się z nagrania **bez żadnego błędu**.
- Obraz 2-D „SQ6EMM” (czas × częstotliwość, 36 kolumn, każda to osobne ciało ramki nadawane i nagrywane po kolei) jest **w pełni czytelny**.
  - Ciała „wszystko włączone” nie da się użyć: fazy się zgrywają, symbol w czasie robi się impulsem (PAPR 35 dB) i nadajnik go przycina.
  - Takie kolumny niosą teraz zwykły losowy QAM.

Obrazki w załącznikach: `paint_sq.png`, `paint_bars.png`, `paint_wf.png`, `paint_2d.png`.

## Jak doszedłem do naszych bajtów w eterze (najtrudniejsza część nocy)

1. **Kolejka już się nie zacina.** Mój pierwszy TXD był zły: miał zły Q_IDX/format, REM_TX_COUNT 31 oznaczający „bez limitu” i śmieciowy DW7. Po poprawce N ramek daje dokładnie N PPDU (raport agenta w `txdone_report.md`).
2. **Konfiguracja EHT-320 to tylko dwa rejestry:** BWCR 0x90 i BN_MODE 0xa4000000. Bisekcja pokazała, że 129 stockowych słów PHY jest zbędnych.
3. **Rate ustawiam przez LWTBL**, od MCS0 do MCS13, z GI 0,8.
4. **Ramka zapisana do PLE (format SF) nie była tym, co szło w eter.**
   - Agent zdemodulował nagrania: model kodera jest poprawiony, a scrambler to x^11+x^9+1 ze stanem `(SCSEED<<4)|0xF`.
   - Dekodowanie pokazało, że po delimiterze A-MPDU MAC wysyła **stary bufor z pamięci**, ten sam niezależnie od tego, co zapiszę.
5. **Działa dopiero układ stockowego trybu testowego**, który znalazłem w zrzucie stockowego PLE:
   - w PLE tylko **TXD typu CT + sprzętowy TXP** (`0000ff01 0 buf0 len|0xc000`), na jedną 64-bajtową stronę;
   - **sama ramka w CRAM WM** (0xe0100000 i dalej, nasz obraz kończy się na 0xe0065188), wskazana przez buf0;
   - **CRAM jest cache'owany write-back.** Po zapisie trzeba wypchnąć D-cache: czytam 256 KB innego obszaru, po jednym słowie na linię. Bez tego MAC wysyła to, co leży w DRAM za cache.

   Procedura `DCACHE_WB` z ROM wymaga pełnego odblokowania, więc jej nie użyłem.

   Wynik: ramka 996 B w eterze jest **bajt w bajt nasza**. MAC sam ustawia bit Retry, przelicza FCS, dodaje delimiter (EOF 0, długość rozbita na bity 4–15 i 2–3) i dopełnia null-delimiterami `00 00 14 4e`.
6. **Ograniczenia, które znalazłem po drodze:**
   - Pole długości w TXP ma 12 bitów, a bity 12–13 to górne bity adresu DMA.
   - **MPDU dłuższe niż ok. 4000 B wiesza MAC TX** (PLE err1 BN2_MACTX_HANG) i zabija ładowanie, nawet po podziale na kilka buforów TXP. Dlatego maluję jednym symbolem MCS9 (3256 B) lub MCS10 (3665 B). MCS13 wymaga 4890 B na symbol, więc na razie odpada.
   - Przydział PLE na całą długość ramki (zamiast 16 słów) daje błąd PLE 00080810 i też zabija ładowanie.
   - Obszar wypychania cache nie może zachodzić na sloty ramek: wtedy wychodzi poprzednie ciało ramki. Czytanie od 0xe0200000 w górę chyba szkodzi; teraz sloty leżą w 0xe0100000–0xe0180000, a wypychanie czyta od 0xe0180000.

## Narzędzia (`re/eht320/tools/`)

- **`ehttx.py`:** nadajnik ze zmiennymi środowiskowymi.
  - Tryb, który działa: `CTTXP=1 PKTFT=0 FBUF=0xe0100000 EVICT=0x40000`.
  - `BODYFILE` podaje ciało ramki, `LWOVR` rate, `BODYSEQ` sekwencję ciał.
- **`capvec.py`, `capseq.py`, `colrun.sh`:** nagrywanie przez band 1 (`colrun.sh` sam przeładowuje i wznawia po zaniku stanu).
- **`goodload.sh`:** przeładowuje, aż trafi dobry stan.
- **Na zdalnym hoście** (`~/work/w1700k-re/ehtrx`, kopia w `re/eht320/rx/`):
  - `model/pbgen.py` generuje ciała ramek;
  - `contrast.py`, `paintplots.py` i `img2d.py` liczą kontrast i rysują wykresy.

## Co nie działa / otwarte

- **Losowy stan po `load` to nadal główny problem.** Ładowanie trafia w stan dobry, w aborty MAC, w „nic” albo w „burzę”. Dobre jest ~1 na 5–10 ładowań, a dobry stan gaśnie po kilku uruchomieniach albo po chwili. `goodload.sh` i `colrun.sh` to obchodzą, ale przyczyny nie znam (objaw: CCA band 2 zajęte w ~80%).
- **„Podłoga” EVM ok. −4 dB** ogranicza kontrast do ~12 dB i uniemożliwia dekodowanie bajtów przy 256/1024-QAM. Mapowanie QAM i segment parser są jednak potwierdzone statystycznie: znaki zgodne w 99%, a każda alternatywa daje EVM gorsze o 15–30 dB.
  - **Wykluczone:**
    - obraz IQ w RX (jest, ale na −25 dB);
    - przesterowanie ADC (w symbolach danych praktycznie zero próbek na szynie);
    - błąd estymaty kanału;
    - prosta nieliniowość.
  - Połowa błędu zmienia się z PPDU na PPDU, połowa powtarza się dla tej samej ramki.
  - Indeks LNA band 1 nie zmienia poziomu, a pole POWER_OFFSET w TXD DW2 jest ignorowane, więc nie udało się rozdzielić TX od RX.
  - **Propozycja: tłumik 10 dB w torze sprzężenia.** Jeśli EVM się poprawi, winna jest kompresja analogowa w RX.
- **Limit ~4000 B na MPDU.** Przyczyny nie znam.
  - Sprawdzone i niewinne: pole MPDU_SIZE w LWTBL DW31 (już 11454), podział na kilka buforów TXP, ALLOCATE_2.
  - Pasowałoby to do limitu 4 KB na TXD+TXP+ramkę.
  - Rozwiązanie otworzyłoby MCS13 i więcej symboli na ramkę.
- **Puncturing:** nie testowałem. Wcześniejszy agent od tego tematu został zatrzymany przez klasyfikator bezpieczeństwa i nie ponawiałem go.
- **Obce łącze 5,8 GHz** (5800–5880 MHz) widać w każdym nagraniu.

## Stan urządzenia

Zostawiłem je ok. 06:30:
- nasz firmware, `load band 2`;
- strumień band 2 na 5760 MHz z 40 MS/s, AGC włączone, uruchomiony;
- strona WWW odpowiada.

TX jest wyłączony, a kolejka ALTX opróżniona.

## Do decyzji

- Czy commitować? W grę wchodzą zmiany w sterowniku (MCU_MSG, RX1) i katalog `re/eht320/`, w tym `rx/` z kodem agenta i zrzuty npz (1,5 GB; dodałem `re/eht320/.gitignore`, który je pomija). Nic nie commitowałem.
