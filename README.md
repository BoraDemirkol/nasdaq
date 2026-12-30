# Hisse analiz

On sektördeki ABD hisselerini tarar, puanlar ve Türkçe rapor yazar: yapay zeka, yarı iletken, veri depolama
ve sunucu, ağ ve optik bağlantı, yapay zeka bulutu ve veri merkezi, elektrik ekipmanı ve soğutma, elektrik
üretimi, uzay, sağlık, biyoinformatik. Yatırım danışmanlığı değildir; çıkan puan şirketleri birbirine göre sıralar.

## Kurulum ve kullanım

```bash
pip install -e ".[test]"
hisse-analiz tara                      # bütün sektörler, rapor raporlar/ klasörüne yazılır
hisse-analiz tara --sektor uzay saglik # yalnızca seçilen sektörler
hisse-analiz izle                      # geçmiş güçlü adayları QQQ ile karşılaştırır
hisse-analiz gece                      # gece ve açılış öncesi fiyatlar, raporlar/gece/ klasörüne
hisse-analiz piyasa                    # VIX, petrol, dolar ve faizle alım hızını önerir
hisse-analiz sina                      # piyasa göstergelerini geçmiş veriyle yeniden sınar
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

Uzay, biyoinformatik ve yapay zeka bulutunda fiyat/kazanç kullanılmaz, çünkü şirketlerin çoğu zarar ediyor.

## Alım zamanı

Piyasa ortamı hisse puanını değiştirmez; ayrılan tutarın kaç parçada kullanılacağını önerir.

| Gösterge | Etki |
|---|---|
| VIX 30 ve üstü | +2: panik dönemlerinden sonra getiri ortalamanın üstünde kalmış |
| Petrol 6 ayda +%25 / -%25 | -1 / +1 |
| Dolar endeksi 6 ayda +%5 / -%5 | -1 / +1 |
| Tahvil faizi, vade farkı, altın | Yalnızca gösterilir; faizde tutarlı bir etki bulunmadı |

Toplam artıysa "Elverişli" (2 parça), sıfırsa "Nötr" (3 parça), eksiyse "Temkinli" (6 parça) olur.
27 Aralık 2026'daki sınamada QQQ'nun sonraki 6 aylık ortalama getirisi, temettü hariç:

| Ortam | 2000 sonrası | 2010 sonrası |
|---|---|---|
| Elverişli | %12 | %15 |
| Nötr | %6 | %9 |
| Temkinli | %3 | %5 |

Eşikler aynı geçmişe bakılarak seçildi ve ayrı dönem sayısı az (ortam başına 8-22). Gelecekte fark daha
küçük olabilir. Temkinli dönemlerde bile getiri ortalamada artıdır; bu yüzden araç "alma" demez.

## Dünya haberleri

`dunya/<TARİH>.json` notu merkez bankası kararlarını, ticaret kısıtlamalarını, savaşları ve petrol arzını kaynaklarıyla
tutar. Her raporda hangi sektörü hangi yönde etkileyebileceği ve izlenecek tarih görünür. Puana katılmaz, çünkü
bu haberlerin etkisi geçmiş veriyle sınanamıyor. Not 7 gün sonra rapordan düşer.
Doğrulanmamış söylentiler ayrı başlıkta, kimin yazdığı ve varsa olasılığıyla verilir.
Haberlere en son ne zaman bakıldığı yazar; `gece` raporu bu bakış 2 saatten eskiyse uyarır.

## Ani olay nöbetçisi

`.github/workflows/nobet.yml` 15 dakikada bir `hisse_analiz/nobet.py` dosyasını çalıştırır (GitHub'ın takvimi geciktiği için
her çalışma sonrakini başlatır; durdurmak için Actions sekmesinde Nöbetçi'yi devre dışı bırak) ve şu işaretlerden birinde taramayı
başlatır: Nasdaq 100 vadelisinde yarım saatte %0,5 (ABD seansında %1) hareket, Trump'ın piyasayı ilgilendiren paylaşımıyla
aynı anda bunun beşte dördü kadar hareket, Polymarket'te bir saatte 15 puanlık olasılık değişimi, listemizdeki bir hissenin Reddit'te birden çok
anılması. Aynı işaret 4 saat susar, günde en çok 4 alarm gider. Olayı önceden bilmez. X (Twitter) ücretli olduğu için izlenmez.

Alarm, 1 numaralı çekme isteğine yorum olarak yazılır ve taramayı o yorum başlatır. İstek birleştirilmiş olsa da çalışır; yorumlarını kilitleme. Denemek için Actions sekmesinde Nöbetçi'yi
"deneme" kutusu işaretli çalıştır.

## Bilinen sınırlar

- Ağırlıklar bir başlangıç tercihidir, geçmiş veriyle sınanmadı. `izle` komutu bunu ileriye dönük ölçer.
- Puan görelidir: pahalı bir sektörün en iyisi de yüksek puan alır.
- Kısa vadeli yatırımların bir kısmı farklı adla raporlanırsa nakit eksik görünebilir.
- Yalnızca ABD'de üç aylık bilanço veren şirketler taranır; TSMC ve ASML gibi yabancı şirketler yoktur.
- Nebius yabancı şirket olarak dosya verdiği için bilançosu `sektorler.yaml` içindeki `elle_bilanco` bölümüne
  elle girilir ve her çeyrekten sonra yenilenmelidir. 200 günden eskirse taramadan çıkar.
- Digital Realty, NextEra, Dominion ve AEP'nin son bilançoları SEC veri tabanında eksik, Cameco Kanada
  doları ve IFRS kullanıyor; bu yüzden listede yoklar.
- Ödenen faiz bulunan borca göre çok yüksekse borç eksik okunmuş sayılır ve borca bağlı ölçütler boş kalır.
- Yeni halka arzlarda 12 aylık veri olmadığından eldeki dönem yıllığa çevrilir ve raporda işaretlenir.
