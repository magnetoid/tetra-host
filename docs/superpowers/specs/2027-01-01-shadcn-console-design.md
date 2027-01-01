# shadcn/ui u celoj konzoli

Stanje: odobreno 1. januara 2027.

## Šta se traži
shadcn/ui na celom dashboardu: analiza njihovog sajta i mesta gde se kod nas može dodati. Cilj je moderniji i
ujednačen izgled, bez gubljenja onoga što danas radi.

## Šta je nađeno
Konzola već stoji na istim temeljima: Tailwind 4, Radix, lucide, sonner, iste uloge boja. Dugmad, kartice, meniji, oznake,
prekidači, oblačići, prazne strane, grafikon i poruke već prate shadcn. Razlike su ovde:

| Kod nas | shadcn/ui | Gde |
|---|---|---|
| Spiskovi izgledaju na dva načina: gole linije i tabela u kartici | Table, Item | oko 20 spiskova: Projects, Domains, Settings, Activity, Platform admin |
| Padajuće liste su sirove, sa strelicom čitača | Native Select, Select | 29 fajlova |
| Svako polje samo slaže naziv, unos, pomoć i grešku | Field, Input Group | 62 fajla |
| Obaveštenja u boji pisana ručno, svako malo drugačije | Alert | 6 fajlova |
| Prozori sa poljima ponavljaju isti omotač | Dialog, Alert Dialog | 8 fajlova, uz 38 koji već dele jedan |
| Biranje više stvari i jedne od nekoliko: sirova polja | Checkbox, Radio Group | 7 fajlova |
| Nema brze pretrage | Command (Cmd+K) | cela konzola |
| Filteri dnevnika promena traže da se zna tačan naziv | Combobox | Audit log, domeni, projekti |
| Detalji se otvaraju na novoj strani ili u prozoru | Sheet | red u logu, promena, deployment |
| Opasne radnje kao obični linkovi u redu | Dropdown Menu na kraju reda | Members, ključevi, domeni |
| Kod za prijavu u jednom običnom polju | Input OTP | prijava, drugi korak |
| Logovi i komande svaki sa svojim okvirom | Code Block (oktobar 2026) | podešavanja, ključevi, uputstva |

Nije za nas: Carousel, Menubar, Navigation Menu, Calendar, elementi za ćaskanje.

## Načini
1. **Zajednički elementi redom, pa strane (preporuka).** Svaki element dobije shadcn oblik u `src/components/ui`, u našim
   bojama, a strane prelaze na njega grupu po grupu. Testovi i pristupačnost ostaju, svaki korak može uživo sam.
   Mana: nekoliko manjih izmena umesto jedne.
2. **Njihov alat prepiše sve fajlove.** Brzo, ali briše ono što su naši dobili (tabela koja se na telefonu slaže, izbor
   napravljen pre učitavanja, vraćanje fokusa), pa bi se to popravljalo na svakoj strani.
3. **Samo nov izgled kroz boje i zaobljenja.** Najjeftinije, ali ne donosi ništa novo za rad.

Base UI je od jula 2026. njihov podrazumevani temelj, ali Radix ostaje podržan i prelazak nije obavezan. Ostajemo na Radixu.

## Koraci, svaki svoj plan i PR
1. **Forme i obaveštenja.** Field, Input Group, Native Select, Checkbox, Radio Group, Alert, Dialog, Input OTP; sve strane
   prelaze na njih.
2. **Spiskovi.** Jedan izgled: tabela u kartici svuda. Radnje reda u meniju na kraju reda. Opasna radnja je crvena i pita.
3. **Cmd+K.** Jedno polje za skok na projekat, aplikaciju, domen ili podešavanje, i za „+ New“. Nudi samo ono što
   osoba sme i što uključeni pluginovi dodaju, iz manifesta. Otvara se i dugmetom na vrhu, zbog telefona.
4. **Detalji sa strane.** Sheet za red u logu, promenu i deployment; adresa ga pamti, pa link radi. Combobox u filterima.

## Ostaje isto
Plava boja, svetla i tamna tema, pokreti, raspored menija, spisak kao početni prikaz projekta, tabovi kao linkovi.
Padajuća lista na telefonu ostaje ona od telefona. Nijedna adresa se ne menja. Bez novih boja i ukrasa.

## Provera
Svaki korak: svi testovi konzole, pristupačnost u obe teme i na telefonu za svaku stranu, test sa pravim serverom, i slike pre
i posle za odobrenje pre PR-a. Strane ne smeju osetno da otežaju: Cmd+K i Input OTP se učitavaju tek kad zatrebaju.
