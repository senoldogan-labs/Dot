# Dot rehberi

[English](guide.md) · Türkçe

Dot, Mac'inizde çalışan bir yardımcıdır. Ne istediğinizi gündelik sözlerle söylersiniz, Dot da yapar: dosya okur ve
yazar, uygulama açar, tarayıcı kullanır; bağladığınızda e-postanız ve takviminizle de çalışır. Attığı her adımı yazar
ve önemli adımlardan önce size sorar.

macOS 15.2 veya sonrası olan bir Mac yeterli. Terminal gerekmez, açmanız gereken bir hesap da yok.

## Dot nedir?

- **Yalnızca yanıt vermez, iş yapar.** Dot bir dosyayı değiştirebilir, bir sayfada tıklayabilir, e-posta
  gönderebilir. Bu yüzden bazı adımlardan önce sorar.
- **Sohbetler, rutinler ve botlar.** Sohbet, bir konuşmayı ve içindeki görevleri tutar. Rutin, Dot'un bir zamana göre
  çalıştırdığı görevdir. Bot, bir tür iş için kurduğunuz yardımcıdır.
- **Okuyabileceğiniz bir kayıt.** Her adım, ne yaptığı ve ne sonuç aldığıyla birlikte saklanır.
- **Durdurmak sizin elinizde.** Bir görevi kendi sohbetinde, her şeyi **Ayarlar › Sistem**'den durdurursunuz.
- **iPhone'unuzda aynı Dot.** Telefon, Mac'inizdeki Dot'un bir ekranı daha; işi Mac yapar.
- **Bir insan değil.** Emin görünse de yanılabilir. Önemli olanı kontrol edin.

## İlk on dakika

### Dot'u kurun

1. Mac'inizde [son sürümü](https://github.com/senoldogann/Dot/releases/latest) açın ve adı `universal.dmg` ile biten
   dosyayı indirin.
2. Dosyayı açın, **Dot**'u **Uygulamalar** (Applications) klasörüne sürükleyin. Dot'u Uygulamalar'dan açın.
3. **Set up Dot** penceresi Mac'i denetler: macOS 15.2 veya sonrası ve tarayıcı işleri için Google Chrome. Chrome yoksa
   **Get Chrome** (Chrome'u indir) sunar ve kurulum yine sürer. **Continue**'ya (Devam) basın.
4. Dot'un yapay zekâsının nereden geleceğini seçin. *Model*, düşünen yapay zekâdır.
   - **Ollama**: modelleri Mac'inizde ya da kendi bulutunda çalıştıran ücretsiz bir uygulama. Önce Ollama'yı açın;
     bulut modelleri için Ollama'da oturum açın.
   - Ya da OpenAI, Anthropic, OpenRouter veya OpenCode Go'dan bir anahtar. *Anahtar*, hizmetin sitesinden kopyaladığınız
     uzun bir koddur; Mac'inizde kalır ve yalnızca o hizmete gider.
5. **Install Dot**'a (Dot'u kur) basın ve bekleyin. Her adım listelenir. Biri başarısız olursa ne yapacağınızı söyler,
   **Try again** (Yeniden dene) kaldığı yerden sürdürür.
6. Dot hazır olunca penceresi kendiliğinden açılır ve Dot menü çubuğunda durur. Önceden başka bir şey kurmanız gerekmez.

### Oturum açın

Dot hesabı yoktur. Dot uygulaması penceresini açarken oturumunuzu da açar. Bir tarayıcı Dot'un oturum açma sayfasını
gösterirse onun yerine Dot uygulamasını açın.

### Mac'te ilk sohbet

1. **Dot'a yaz** yazan kutuya "Hafta sonu gezisi için bir bavul listesi hazırla" yazın ve gönderin.
2. Dot önce bir soru sorabilir; aynı kutuda yanıtlayın.
3. Bitince yanıt görünür. **… çalıştı** satırı, attığı adımları açar.
4. Aynı kutuda devam edin: "Kabin bagajına sığsın." Dot konuşmayı hatırlar.
5. Dot'a bir belge ya da resim vermek için **+**'ya basıp **Dosya ekle**'yi seçin.
6. Hangi uygulamada olursanız olun, ⌘⇧Space Dot'la yeni bir sohbet açar.

Dot çalışırken pencereyi kapatabilirsiniz. İş sürer, yanıt sohbette sizi bekler.

### iPhone'da ilk sohbet

iPhone, Mac'inizdeki Dot'a **Tailscale** üzerinden ulaşır: kendi cihazlarınızı birbirine özel olarak bağlayan ücretsiz
bir uygulama. iPhone'da iOS 17.5 veya sonrası gerekir.

1. Mac'te **Ayarlar › Cihazlar**'ı açın ve oradaki üç adımı sırayla yapın: Tailscale'i kurun (**Tailscale'i al**),
   **Kur**'a, sonra **Dot'u yeniden başlat**'a basın. Sayfa neyin bittiğini, neyin kaldığını gösterir.
2. iPhone'a Tailscale'i kurun ve aynı hesapla oturum açın.
3. Mac'te **Bir telefon kur** altında **Dot'u aç**'ı seçin ve QR kodunu iPhone'un kamerasıyla okutun. Safari Dot'u
   açar.
4. Safari'de **Paylaş › Ana Ekrana Ekle**'yi seçin.
5. Mac'te **Oturum açma kodu** altında **Kodu göster**'e basın. iPhone'da Dot'u yeni simgesinden açın ve kodu yazın.
   Bir kod tek kez ve on dakika geçerlidir.
6. Mac'teki sohbetleriniz listededir. Bavul listesini açın ve devam edin.

- Telefon, Mac açık ve uyanıkken Dot'a ulaşır. Ayarlar › Cihazlar'daki **Şarj olurken bu Mac'i uyanık tut**, Mac prize
  takılıyken işe yarar; kapağı kapalı bir MacBook yine de uyur.
- **Dot Next**, deneysel bir iPhone uygulamasıdır (iOS 26 veya sonrası). Apple'ın deneme sürümleri
  uygulaması TestFlight'tan **Dot Next Agent** adıyla gelir ya da Mac'ten kurulur
  (`ios/Next/scripts/install_phone.sh`). Eşlemek için Mac'te **Kodu göster**'e basın
  ve kodun yanındaki ikinci QR kodunu okutun.
- Bir telefonu kaldırmak için **Ayarlar › Cihazlar**'ı kullanın; oturumu hemen kapanır.
- [Dot telefonda](phone.md) her ayrıntıyı ve bir adım işlemezse ne yapacağınızı anlatır (İngilizce).

## İş istemek

İstediğiniz sonucu, nerede olacağını ve neyin olmaması gerektiğini söyleyin:

- "Gelen kutumdaki otel onayını bul ve giriş saatini söyle."
- "Kütüphanenin sitesini aç ve cumartesi saatlerine bak."
- "Bu e-postaya bir yanıt taslağı yaz, ama gönderme."

- Hesaplarınızı önce **Ayarlar › Uygulamaları bağla**'dan bağlayın.
- Kendinizi **Ayarlar › Bellek**'te anlatın, örneğin "Bana Türkçe yanıt ver", ve **Hatırla**'ya basın.

### Dot çalışırken

- Mesajınızın altındaki satır, Dot'un şu an ne yaptığını söyler.
- **Durdur** görevi bitirir. Yapılmış olan yapılmış kalır.
- Dot çalışırken mesaj gönderirseniz seçersiniz: **Sıraya al** bu görevden sonra başlatır, **Şimdi yönlendir** onu
  göreve iletir.

### Bittiğinde

- Yanıt son mesajdır. **… çalıştı** her adımı ve sonucunu açar.
- Görev dosya değiştirdiyse **Görevin değiştirdikleri** onları listeler: **İncele** açar, **Geri al** geri alır.
- **Yeniden dene** yeniden sorar: yanıt ve sonrasında gelenler sohbetten çıkar. **Dosya değişikliklerini geri al ve
  dene** dosyaları da geri alır.
- Her sohbet kenar çubuğunda **Sohbetler** altında kalır.

### Dot'un size ihtiyacı olduğunda

Bazı adımlar sizindir: bir parola, "insan olduğunuzu kanıtlayın" denetimi, macOS'un istediği bir izin. Dot durur ve
adımı size bırakır. Siz yapın, sonra **Yaptım**'a basın. **Tarayıcıyı devral** sayfayı size verir, **Denetimi geri
ver** geri verir.

## Dot önce neyi sorar?

### Soru kartı

Bir adım onayınızı gerektirdiğinde sohbette **Dot size soruyor** kartı, Dot'un ne yapmak istediğiyle çıkar. **İzin
ver** ya da **Şimdi değil**'i seçin. **Bundan bir kural yap** yanıtınızı sonraki sefer için saklar.

**Ayarlar › Kurallar**'da kendi sözlerinizle bir kural yazabilirsiniz, örneğin "Bir şeyi silmeden önce bana sor". Dot
bunu bir kurala çevirir ve bir şey değişmeden önce size gösterir.

### Modlar

Her sohbetin bir **Onay modu** vardır; mesaj kutusunun yanındaki **Model ve seçenekler**'dedir.

| Mod | Anlamı |
| --- | --- |
| **Denetimli** | Her değişikliği siz onaylarsınız: dosyalar, komutlar, tıklamalar, mesajlar. |
| **Düzenlemeleri kabul et** | Varsayılan. Düzenlemeler ve gündelik işler yapılır; gerisini Dot size sorar. |
| **Otomatik** | İkinci bir yapay zekâ, istediklerinize bakarak sizin yerinize yanıtlar. Yalnızca emin olmadığı şeyler ve Dot'un kendi dosyaları size sorulur. |
| **Yalnızca ödemede sor** | Dot yalnızca ödemeden önce sorar. Gerisi yapılır; kayıt neden sorulacağını yazar. |

Ana ekranda seçtiğiniz mod, o tarayıcıda sonraki yeni sohbet için hatırlanır. Dot'un ne yaptığını öğrenirken
**Denetimli** iyi bir başlangıçtır.

### Serbest mod

**Serbest mod**, bütün sohbetler için tek bir anahtardır: **Ayarlar › Kurallar**'da, **Dot nasıl sorar** altında.
Başta kapalıdır. Açıkken sohbetin modu ne olursa olsun hiçbir görev size ödeme dışında bir şey sormaz: Dot sizin için
e-posta ve mesaj gönderir, paylaşım yapar ve neden sorulacağını yazar. Telefondan açarken önce onayınızı ister.

### Ödemeler her zaman sizi bekler

**Dot ödeme yapmadan önce her zaman onayınızı bekler; her modda, Serbest modda da. Hiçbir kural bunu kapatamaz.**

- Onayınız bir tıklama değil, kendi kanıtınızdır: Dot Next'te Face ID ya da Mac'inizin Dot Next'te onaylanmış bir
  passkey'i (passkey, cihazlarınızın sizin için sakladığı bir oturum açma yoludur). **Ayarlar › Cihazlar**'da, **Ödemeleri
  onaylamak** altında kurun.
- Kimse yanıtlamazsa ödeme yapılmaz.

### Sesle başlatılan görevler

**Dot ile konuş**'la başlattığınız bir görev, mesaj ya da e-posta göndermeden, paylaşım yapmadan, yayımlamadan ya da
silmeden önce ekrana dokunmanızı bekler; her modda, Serbest modda da. Mikrofon odadaki her sesi duyar; bu son adım bu
yüzden sizindir. Onay asla sesle verilmez.

## Rutinler

**Rutin**, Dot'un sonra çalıştırdığı bir istektir; bir kez ya da tekrar tekrar: cuma özeti, sabahları bir siteye bakış.

1. Kenar çubuğunda **Rutinler**'i açın (bu, **Ayarlar › Zamanlanmış görevler**'dir) ve **Yeni rutin**'e basın.
2. Bir **Ad** verin ve isteği **Hedef** altına yazın. Her seferinde aynı sözler çalışır; "bu hafta" değil, "önümüzdeki
   hafta" yazın.
3. **Ne zaman** altında **Bir kez**'i seçip tarih ve saati girin, ya da **Tekrarlar**'ı seçip **Her saat**, **Her gün
   09:00'da**, **Hafta içi 09:00'da** veya **Pazartesileri 09:00'da**'ya basın. Başka bir saat için bir sohbette Dot'a
   söyleyin: "Hafta içi her gün 7:30'da bugünkü toplantılarımı söyle." Rutini sizin için o kurar.
4. **Bildirimler** altında ne zaman haber vereceğini seçin: **Her zaman**, **Yalnızca başarısız olursa ya da bana
   ihtiyacı olursa** ya da **Asla**.
5. **Rutin ekle**'ye basın.

- Rutin yalnızca Mac'iniz uyanıkken ve Dot çalışırken çalışır. Kaçırdığı saat atlanır, sonradan telafi edilmez.
- Her çalışma yeni bir sohbet açar; **Sohbet** altında **Aynı sohbet**'i seçerseniz hep aynı sohbette sürer.
- **Şimdi çalıştır** hemen başlatır. Satırındaki anahtar onu duraklatır. **Geçmiş** çalışmalarını listeler.
- **Yalnız bir şey değişince çalış** onu sessizleştirir: her satıra bir web adresi ya da "mail" yazın. Dot önce yapay
  zekâ kullanmadan onlara bakar; görevi yalnızca bir şey değiştiyse ve en geç her altıncı seferde başlatır.

## Botlar

**Bot**, bir kez kurduğunuz bir yardımcıdır: bir adı, bir işi, talimatları, kullanabileceği eylemleri, kendi modeli ve
modu vardır. Sizinle tek bir konuşma sürdürür; daha önce söylediklerinizin üstüne kurar.

1. Kenar çubuğunda **Yeni bot**'a basın.
2. Bir **Ad** verin ve **Ne yapmalı?** sorusunu bir satırla yanıtlayın: "Her sabah gelen kutuma bak ve neyin yanıt
   beklediğini söyle."
3. İsterseniz **Talimatlar**'ı boş bırakın: **Oluştur**'a bastığınızda Dot yazar.
4. Kullanabileceği eylemleri ya da **Tüm eylemler**'i seçin ve **Oluştur**'a basın.

- Botlarınız kenar çubuğunda **Botlar** altındadır. Bir bota kendi sohbetinde yazın.
- Botun **…** menüsündeki **Yeniden başla** boş bir sohbet açar; eskisi kalır.
- **Hazır botlar**, sık yapılan işler için önceden yazılmış botlardır.
- Tekrar tekrar istediğiniz bir iş için bot kurun. Tek seferlik bir iş için sıradan bir sohbet daha kolaydır.

## Dot'la sesli konuşmak

### Dikte

Mesaj kutusundaki mikrofona basın ve konuşun. Sözleriniz kutuya yazılır; kontrol edip gönderin. Yalnızca sesle hiçbir
şey gönderilmez. Mac'iniz yapabiliyorsa (macOS 26 veya sonrası) söylediklerinizi iPhone'dan gelse de Mac'in kendisi
yazıya döker ve sesi başka kimse almaz. Yapamıyorsa bunu tarayıcı yapar; ses Apple'a ya da Google'a gidebilir. Dot ses
kaydı saklamaz.

### Dot ile konuş

**Dot ile konuş**, Mac'te sesli bir konuşmadır: siz konuşursunuz, Dot sesli yanıtlar; iş gerektiren şey sohbette bir
görev olur.

- **Ayarlar › Genel › Ses**'te, **Dot ile konuş (Gemini Live)** altında açın. Apple'ın kendi çipli bir Mac (M1 veya
  sonrası) ve **Ayarlar › Yapay zekâ hizmetleri**'nde bir Google AI Studio anahtarı gerekir.
- **Konuşurken mikrofonun duyduğu Google'a gider**; işle ilgili kısa satırlar da seslendirilmek üzere oraya gider.
  Google'ın ücretsiz katmanında Google bunları ürünlerini geliştirmek için kullanabilir.
- Konuşmayı bitirmek görevi durdurmaz: yanıtı sohbette bekler. Görevi **Durdur** durdurur.

Bir yanıtı sesli dinlemek için altındaki hoparlöre basın; iPhone'da yanıtı basılı tutup **Sesli oku**'yu seçin.

## Bir şey ters gittiğinde

### Durdurmak

- **Tek bir görev:** sohbetindeki **Durdur**.
- **Her şey:** **Ayarlar › Sistem › Acil durdurma**, **Her şeyi durdur**. Bütün görevleri bitirir ve **Serbest bırak**'a
  basana kadar hiçbir rutin başlamaz.
- Durdurmak olanı geri almaz. Giden bir mesaj gitmiştir.

### Geri almak

**Görevin değiştirdikleri** altındaki **Geri al**, görevin dosyalarını eski haline getirir. Önce görevin bitmesini
bekler.

- Yalnızca dosyalar geri gelir. Gönderilen mesajlar, paylaşımlar ve sitelerdeki değişiklikler olduğu gibi kalır.
- Görevden sonra sizin değiştirdiğiniz bir dosya, bıraktığınız gibi kalır.

### Nereye bakmalı?

- **Sohbet:** yanıt, adımları ve **Görevin değiştirdikleri**.
- **Model yok:** ana ekrandaki **Bir model kur** kartı neyin eksik olduğunu söyler; **Ayarlar › Modeller** ya da
  **Ayarlar › Yapay zekâ hizmetleri**'nden düzeltin.
- **Telefon Dot'a ulaşamıyor:** **Ayarlar › Cihazlar** neyin kaldığını gösterir. Mac uyanık, Tailscale de ikisinde açık
  ve oturumu açık olmalı.
- **Bir rutin çalışmadı:** **Rutinler**'deki satırı en son ne zaman çalıştığını ve neden atladığını söyler.
- **Başka bir şey:** **Ayarlar › Sistem**'de sağlık denetimleri ve **Dot'u yeniden başlat** vardır; **Ayarlar ›
  Tanılama**'da size yardım eden birine gönderebileceğiniz Dot günlüğü durur.

### Dot istemediğiniz bir şey yaptıysa

1. Durdurun.
2. Adımlarını okuyun.
3. Dosyaları geri alın.
4. Dot'un geri alamadığını, örneğin gönderilmiş bir mesajı, elle düzeltin.
5. Bir dahaki sefere sorması için daha sıkı bir mod seçin ya da **Ayarlar › Kurallar**'a bir kural ekleyin.

## Gizlilik, açık sözlerle

- **Dot, onu yapanlara hiçbir şey göndermez**: kullanım sayısı yok, çökme raporu yok. Uygulama GitHub'a yeni sürüm
  olup olmadığını sorduğunda bu istek sizden hiçbir şey taşımaz.
- **Yapay zekâ hizmeti işi görür.** Bir görevi yapmak için Dot yapay zekâ modeline isteğinizi, konuşmayı ve okuduklarını
  (dosyalar, sayfalar, ekran görüntüleri) gönderir. Varsayılan olarak bu, Ollama üzerinden bir bulut modelidir; yani
  Mac'inizden çıkar. Mac'te kalsın istiyorsanız **Ayarlar › Modeller**'de Mac'inizde çalışan modelleri seçin.
- **Bağladığınız her şey kendi payını alır.** E-posta hizmetiniz, Dot'un girdiği bir site ya da bir arama motoru,
  Dot'un ona gönderdiğini alır.
- **Ses:** Mac'in yazıya dökebildiği yerde dikte Mac'inizde kalır. **Dot ile konuş** açıkken sesi Google'a gönderir.
- **Parolalar ve kartlar:** Dot'un bir sayfadan okudukları, **Yalnızca ödemede sor** dışında parola ve kart
  alanlarını içermez. **Yalnızca ödemede sor** ve **Serbest mod** bazı güvenlik denetimlerini atlar; onları
  güvendiğiniz işler için kullanın.
- **Dot'a kim ulaşabilir:** Dot'un sayfası bu Mac'te ve kendi Tailscale ağınız üzerinden telefonlarınızda açılır. Genel
  internette değildir.
- **macOS izinleri** (mikrofon, ekran kaydı, erişilebilirlik) **Sistem Ayarları › Gizlilik ve Güvenlik**'te sizin
  vereceğiniz izinlerdir.

## Daha fazlası (İngilizce)

- [Getting started](index.md) ve [Project overview](overview.md): kurulum ve gereksinimler.
- [Autonomy](autonomy.md) ve [Safety and privacy](safety.md): bütün modlar ve Mac'ten çıkan her şey.
- [Memory and schedules](memory-and-schedules.md) ve [Bots](agents-and-campaigns.md): rutinler ve botların tamamı.
- [Dot on the phone](phone.md): Tailscale, eşleme ve iPhone uygulaması.
- [Status and known limits](limits.md): Dot'un henüz yapmadıkları.
