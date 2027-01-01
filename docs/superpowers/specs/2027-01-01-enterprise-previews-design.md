# Enterprise ekrani kao izgled

Odobreno 1. januara 2027. ("Da, svih 12").

**Zašto:** videti celinu enterprise panela pre nego što se išta od toga pravi u pozadini.

**Šta:** jedan dodatak, `previews`, sa 12 ekrana na izmišljenim podacima. Svaki na vrhu piše da je "Preview" i da ništa ne
čuva, a „(preview)“ stoji i u meniju i u svakom prozoru. Dugmad i polja rade samo na strani.

| Gde | Ekrani |
|---|---|
| Settings | Roles, Sign-in rules, Alerts, Billing, Company |
| Platform admin | Recovery, Servers, Resellers, Branding, Availability |
| Podešavanja projekta | Approvals |
| Podešavanja aplikacije | WordPress |

**Ko vidi:** samo platform admini (`audience="platform_admin"`), i to tek kad ga uključe. Kupac ne sme da pomisli da
neko pravilo bezbednosti važi ako ne važi. Zato opis dodatka dobija `starts_off`: bez reda u bazi je isključen.

**Pristupi:** (1) dodatak sa opisom u pozadini, izabrano: isti put kao svi ekrani, gasi se jednim prekidačem; (2) ekrani
samo na probnim podacima: ne vide se na pravom panelu; (3) slike ili skice van konzole: ne isprobavaju se.

**Nije deo ovoga:** nove rute, tabele, CLI i MCP. Kad ekran dobije pravu pozadinu, prelazi u svoj dodatak i gubi "Preview".
Polja za broj kartice, lozinke i ključeve nema ni kao izgled.
