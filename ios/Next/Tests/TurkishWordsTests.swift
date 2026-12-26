import XCTest

@testable import DotNext

/// What a Turkish voice is given to say (item 4311).
final class TurkishWordsTests: XCTestCase {
    func testNumbersTimesMoneyAndSignsAreReadOutLikeAPerson() {
        let said: [(String, String)] = [
            ("Alarm yarın 07.00'de çalacak.", "Alarm yarın yedide çalacak."),
            ("Alarm yarın 06.30'da çalacak.", "Alarm yarın altı buçukta çalacak."),
            ("Toplantın 14.30'da başlıyor.", "Toplantın on dört otuzda başlıyor."),
            ("Dişçi randevusu takvimde: yarın 15.45.", "Dişçi randevusu takvimde: yarın on beş kırk beş."),
            ("Randevun 15 Ocak Perşembe saat 09:45'te.", "Randevun on beş Ocak Perşembe saat dokuz kırk beşte."),
            ("Saat 13.05, tren 13.20'de.", "Saat on üç sıfır beş, tren on üç yirmide."),
            ("Toplantı 24.12.2026 tarihinde.", "Toplantı yirmi dört Aralık iki bin yirmi altı tarihinde."),
            ("Bugün 24 Aralık 2026, perşembe.", "Bugün yirmi dört Aralık iki bin yirmi altı, perşembe."),
            ("2026'da 365 gün var.", "iki bin yirmi altıda üç yüz altmış beş gün var."),
            ("Pilin %82.", "Pilin yüzde seksen iki."),
            ("Yağmur ihtimali %80, akşam %20'ye düşüyor.", "Yağmur ihtimali yüzde seksen, akşam yüzde yirmiye düşüyor."),
            ("Dışarısı -2°C, hissedilen -7 derece.", "Dışarısı eksi iki derece, hissedilen eksi yedi derece."),
            ("Hesabında 1.250,75 TL var.", "Hesabında bin iki yüz elli lira yetmiş beş kuruş var."),
            ("Faturan 1.250 TL, son ödeme 3 Ocak.", "Faturan bin iki yüz elli lira, son ödeme üç Ocak."),
            ("Uber 12,40 € tuttu.", "Uber on iki avro kırk sent tuttu."),
            ("₺350 ve $20", "üç yüz elli lira ve yirmi dolar"),
            ("Hesap $12.50 tuttu.", "Hesap on iki dolar elli sent tuttu."),
            ("Bitcoin $97,250.50 oldu, $1,200 arttı.", "Bitcoin doksan yedi bin iki yüz elli dolar elli sent oldu, bin iki yüz dolar arttı."),
            ("Kahve 95.50 TL.", "Kahve doksan beş lira elli kuruş."),
            ("Numarası 0532 123 45 67.", "Numarası sıfır beş yüz otuz iki, yüz yirmi üç, kırk beş, altmış yedi."),
            ("Numarası 05321234567.", "Numarası sıfır beş yüz otuz iki, yüz yirmi üç, kırk beş, altmış yedi."),
            ("Doğrulama kodun 482913.", "Doğrulama kodun dört sekiz iki, dokuz bir üç."),
            ("Kod 004217.", "Kod sıfır sıfır dört, iki bir yedi."),
            ("Sürüm 27.2 yüklü.", "Sürüm yirmi yedi nokta iki yüklü."),
            ("15 dk sürer, 3,2 km uzakta.", "on beş dakika sürer, üç virgül iki kilometre uzakta."),
            ("Ekran süresi 4 sa 12 dk.", "Ekran süresi dört saat on iki dakika."),
            ("Yol 1.250.000 m² ve 3 km.", "Yol bir milyon iki yüz elli bin metrekare ve üç kilometre."),
            ("Dosya 2,4 GB, 5G açık.", "Dosya iki virgül dört gigabayt, beş ge açık."),
            ("3. sıradaki e-postayı açtım. 23. kat.", "üçüncü sıradaki e-postayı açtım. yirmi üçüncü kat."),
            ("Saat 3. Sonra çıkarız.", "Saat üç. Sonra çıkarız."),
            ("Yarın 9-10 arası boşsun.", "Yarın dokuz ile on arası boşsun."),
            ("10:00-11:00 arası toplantı var.", "on ile on bir arası toplantı var."),
            ("Skor 3-1, Galatasaray kazandı.", "Skor üç bir, Galatasaray kazandı."),
            ("Dr. Ayşe Yılmaz ile saat 16.00'da.", "doktor Ayşe Yılmaz ile saat on altıda."),
            ("ali@example.com adresine yolladım.", "ali et example nokta com adresine yolladım."),
            ("www.hsl.fi adresini açtım.", "hsl nokta fi adresini açtım."),
            ("1,5 kilo", "bir virgül beş kilo"),
            ("Toplam 1984 adım", "Toplam bin dokuz yüz seksen dört adım"),
            ("Tamam. Bitti.", "Tamam. Bitti."),
        ]
        for (text, expected) in said { XCTAssertEqual(TurkishWords.spoken(text), expected) }
    }

    func testForeignNamesAreSpelledTheTurkishWay() {
        let said: [(String, String)] = [
            ("WhatsApp'ta Ali'ye yazdım.", "vatsap'ta Ali'ye yazdım."),
            ("Bunu App Store açar, whatsapp değil.", "Bunu ep stor açar, vatsap değil."),
            ("MacBook'un Wi-Fi ve Bluetooth ayarı, iPhone'da Spotify", "mekbuk'un vayfay ve blutuut ayarı, ayfon'da spotifay"),
            ("Outlook'u açtım, McDonald’s ve Coca-Cola yok", "aut luk'u açtım, mekdonılds ve koka kola yok"),
            ("Şapka, zoomlu macera", "Şapka, zoomlu macera"),
            ("TBMM'de oylama var, NATO'da yok.", "te be me me'de oylama var, NATO'da yok."),
        ]
        for (text, expected) in said { XCTAssertEqual(TurkishWords.sounded(text), expected) }
    }
}
