# Hisse analiz

Yapay zeka, yarı iletken, uzay, sağlık ve biyoinformatik sektörlerindeki ABD hisselerini tarar, puanlar ve
Türkçe rapor yazar. Yatırım danışmanlığı değildir; çıkan puan şirketleri birbirine göre sıralar.

## Kurulum ve kullanım

```bash
pip install -e ".[test]"
hisse-analiz tara                      # bütün sektörler, rapor raporlar/ klasörüne yazılır
hisse-analiz tara --sektor uzay saglik # yalnızca seçilen sektörler
hisse-analiz izle                      # geçmiş güçlü adayları QQQ ile karşılaştırır
pytest
```

API anahtarı gerekmez. SEC, istek yapanın kendini tanıtmasını ister; `SEC_KIMLIK="Ad Soyad eposta"` ile
kendi bilgini verebilirsin. Claude Code içinde `/hisse-tara` haber ve risk incelemesini de yapar.

## Puan nasıl hesaplanır

1. Son 12 aylık bilanço SEC'den ([edgartools](https://github.com/dgunning/edgartools)), günlük fiyat Yahoo
   Finance'ten gelir.
2. Her ölçütte şirket, kendi sektöründeki diğer şirketlere göre 0-100 arası sıralanır.
3. Sıralamalar `hisse_analiz/sektorler.yaml` içindeki sektöre özel ağırlıklarla toplanır. Hisse listesi ve
   ağırlıklar oradan değiştirilir.
4. Kaynaklı ve en çok 14 günlük haber notu puanı en fazla 10 puan oynatır.
5. 65 ve üstü "Güçlü aday", 45-65 "İzle", altı "Zayıf" olur. Ağırlıkların %60'ından azı
   hesaplanabiliyorsa puan verilmez.

| Ölçüt | Anlamı |
|---|---|
| pe | Piyasa değeri / son 12 ay net kâr. Zararda olan 0 puan alır |
| pb | Piyasa değeri / özkaynak (defter değeri) |
| ev_sales | (Piyasa değeri + borç - nakit) / satış |
| fcf_yield | Serbest nakit akışı / piyasa değeri |
| rev_growth | Son 12 ay satışının bir önceki yıla göre artışı |
| op_margin, roe | Faaliyet kârı / satış, net kâr / özkaynak |
| net_cash_ratio | (Nakit - borç) / piyasa değeri |
| runway | Nakdin bugünkü harcama hızıyla kaç yıl yeteceği |
| dilution | Hisse sayısının yıllık artışı |
| momentum_6m | 6 aylık fiyat değişimi |

Uzay ve biyoinformatikte fiyat/kazanç kullanılmaz, çünkü şirketlerin çoğu zarar ediyor.

## Bilinen sınırlar

- Ağırlıklar bir başlangıç tercihidir, geçmiş veriyle sınanmadı. `izle` komutu bunu ileriye dönük ölçer.
- Puan görelidir: pahalı bir sektörün en iyisi de yüksek puan alır.
- Kısa vadeli yatırımların bir kısmı farklı adla raporlanırsa nakit eksik görünebilir.
- Yalnızca ABD'de üç aylık bilanço veren şirketler taranır; TSMC ve ASML gibi yabancı şirketler yoktur.
- Yeni halka arzlarda 12 aylık veri olmadığından eldeki dönem yıllığa çevrilir ve raporda işaretlenir.
