# Dot rehberi

[English](guide.md) · Türkçe

Dot, Mac'inizde çalışan bir yardımcıdır. Ne istediğinizi gündelik sözlerle söylersiniz, Dot da yapar: dosya okur ve
yazar, uygulama açar, tarayıcı kullanır; bağladığınızda e-postanız ve takviminizle de çalışır. Attığı her adımı yazar
ve önemli adımlardan önce size sorar.

macOS 15.2 veya sonrası olan bir Mac yeterli. Terminal yalnızca kurarken gerekir, açmanız gereken bir hesap da yok.

## Dot nedir?

- **Yalnızca yanıt vermez, iş yapar.** Dot bir dosyayı değiştirebilir, bir sayfada tıklayabilir, e-posta
  gönderebilir. Bu yüzden bazı adımlardan önce sorar.
- **Sohbetler, rutinler ve botlar.** Sohbet, bir konuşmayı ve içindeki görevleri tutar. Rutin, Dot'un bir zamana göre
  çalıştırdığı görevdir. Bot, bir tür iş için kurduğunuz yardımcıdır.
- **Okuyabileceğiniz bir kayıt.** Her adım, ne yaptığı ve ne sonuç aldığıyla birlikte saklanır.
- **Durdurmak sizin elinizde.** Bir görevi kendi sohbetinde, her şeyi telefondaki **Her şeyi durdur** ile durdurursunuz.
- **iPhone'unuzdan yönetilir.** Dot'la iPhone uygulamasından konuşursunuz; işi Mac yapar.
- **Bir insan değil.** Emin görünse de yanılabilir. Önemli olanı kontrol edin.

## İlk on dakika

### Dot'u kurun

1. Mac'inizde **Terminal**'i açın ve [Install from source](index.md#install-from-source) (kaynaktan kurulum) adımlarını
   izleyin: önce birkaç ücretsiz araç, sonra Dot kurulur. Tarayıcı işleri için Google Chrome gerekir.
2. `uv run dotx setup`, Dot'un yapay zekâsının nereden geleceğini sorar. *Model*, düşünen yapay zekâdır.
   - **Ollama**: modelleri Mac'inizde ya da kendi bulutunda çalıştıran ücretsiz bir uygulama. Önce Ollama'yı açın;
     bulut modelleri için Ollama'da oturum açın.
   - Ya da OpenAI, Anthropic, OpenRouter veya OpenCode Go'dan bir anahtar. *Anahtar*, hizmetin sitesinden kopyaladığınız
     uzun bir koddur; Mac'inizde kalır ve yalnızca o hizmete gider.
3. Bitince Dot arka planda çalışır ve her oturum açışınızda yeniden başlar. Açık tutmanız gereken bir Dot penceresi
   yoktur.

### iPhone'u eşleyin

iPhone, Mac'inizdeki Dot'a **Tailscale** üzerinden ulaşır: kendi cihazlarınızı birbirine özel olarak bağlayan ücretsiz
bir uygulama.

1. Mac'te Dot klasöründe `pair/install.sh` çalıştırın. **Dot Pair**'i derler ve açar.
2. Dot Pair'in gösterdiği adımı izleyin (Tailscale'i kurun ya da açın, **Kur**, Dot'u yeniden başlatın); QR kodu
   çıkana kadar sürdürün.
3. iPhone'a Tailscale'i kurun ve aynı hesapla oturum açın.
4. Deneysel iPhone uygulaması **Dot Next**'i (iOS 26 veya sonrası) alın: Apple'ın deneme sürümleri uygulaması
   TestFlight'tan **Dot Next Agent** adıyla ya da Mac'ten kurarak (`ios/Next/scripts/install_phone.sh`).
5. Dot Next'te QR kodunu okutun.

- Telefon, Mac açık ve uyanıkken Dot'a ulaşır. Telefondaki **Ayarlar › Cihazlar**'da **Şarj olurken Mac'i uyanık
  tut**, Mac prize takılıyken işe yarar; kapağı kapalı bir MacBook yine de uyur.
- Bir telefonu kaldırmak için Dot Pair'de yanındaki **Kaldır**'a basın; oturumu hemen kapanır.
- [Dot telefonda](phone.md) her ayrıntıyı ve bir adım işlemezse ne yapacağınızı anlatır (İngilizce).

### İlk sohbet

1. **Dot'a yaz** yazan kutuya "Hafta sonu gezisi için bir bavul listesi hazırla" yazın ve gönderin.
2. Dot önce bir soru sorabilir; aynı kutuda yanıtlayın.
3. Bitince yanıt görünür.
4. Aynı kutuda devam edin: "Kabin bagajına sığsın." Dot konuşmayı hatırlar.
5. Dot'a bir belge ya da resim vermek için **+**'ya basıp ekleyin.

Dot çalışırken uygulamayı kapatabilirsiniz. İş sürer, yanıt sohbette sizi bekler.

## İş istemek

İstediğiniz sonucu, nerede olacağını ve neyin olmaması gerektiğini söyleyin:

- "Gelen kutumdaki otel onayını bul ve giriş saatini söyle."
- "Kütüphanenin sitesini aç ve cumartesi saatlerine bak."
- "Bu e-postaya bir yanıt taslağı yaz, ama gönderme."

- Hesaplarınızı önce **Ayarlar › Uygulamaları bağla**'dan bağlayın.
- Kendinizi **Ayarlar › Bellek**'te anlatın, örneğin "Bana Türkçe yanıt ver", **Yeni not** ile.

### Dot çalışırken

- Mesajınızın altındaki satır, Dot'un şu an ne yaptığını söyler.
- **Durdur** görevi bitirir. Yapılmış olan yapılmış kalır.
- Dot çalışırken mesaj gönderirseniz seçersiniz: **Sıraya al** bu görevden sonra başlatır, **Şimdi yönlendir** onu
  göreve iletir.

### Bittiğinde

- Yanıt son mesajdır. **Adımları göster** her adımı ve sonucunu gösterir.
- Görev dosya değiştirdiyse sohbet menüsündeki **Değişiklikler ve dosyalar** onları listeler; **Geri al** geri alır.
- **Yeniden dene** yeniden sorar: yanıt ve sonrasında gelenler sohbetten çıkar. **Dosya değişikliklerini geri al ve
  dene** dosyaları da geri alır.
- Her sohbet sohbet listesinde kalır.

### Dot'un size ihtiyacı olduğunda

Bazı adımlar sizindir: bir parola, "insan olduğunuzu kanıtlayın" denetimi, macOS'un istediği bir izin. Dot durur ve
adımı size bırakır. Siz yapın, sonra **Yaptım**'a basın. **Devral**, siz geri verene kadar Dot'un ekranını size verir.

## Dot önce neyi sorar?

### Soru kartı

Bir adım onayınızı gerektirdiğinde sohbette **Dot size soruyor** kartı, Dot'un ne yapmak istediğiyle çıkar. **İzin
ver** ya da **Şimdi değil**'i seçin. **Bundan bir kural yap** yanıtınızı sonraki sefer için saklar.

**Ayarlar › Erişim › Dot nasıl sorar**'da kendi sözlerinizle bir kural yazabilirsiniz, örneğin "Bir şeyi silmeden önce
bana sor". Dot bunu bir kurala çevirir ve bir şey değişmeden önce size gösterir.

### Modlar

Her sohbetin bir **Onay modu** vardır; sohbetin ayarlarındadır.

| Mod | Anlamı |
| --- | --- |
| **Denetimli** | Her değişikliği siz onaylarsınız: dosyalar, komutlar, tıklamalar, mesajlar. |
| **Düzenlemeleri kabul et** | Varsayılan. Düzenlemeler ve gündelik işler yapılır; gerisini Dot size sorar. |
| **Otomatik** | İkinci bir yapay zekâ, istediklerinize bakarak sizin yerinize yanıtlar. Yalnızca emin olmadığı şeyler ve Dot'un kendi dosyaları size sorulur. |
| **Yalnızca ödemede sor** | Dot yalnızca ödemeden önce sorar. Gerisi yapılır; kayıt neden sorulacağını yazar. |

Seçtiğiniz mod, telefonda sonraki yeni sohbet için hatırlanır. Dot'un ne yaptığını öğrenirken
**Denetimli** iyi bir başlangıçtır.

### Serbest mod

**Serbest mod**, bütün sohbetler için tek bir anahtardır: **Ayarlar › Erişim › Dot nasıl sorar**'da.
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

1. **Ayarlar › Zamanlanmış görevler**'i açın ve **Yeni zamanlanmış görev**'e basın.
2. Bir **Ad** verin ve isteği **Dot'un yapacağı** altına yazın. Her seferinde aynı sözler çalışır; "bu hafta" değil,
   "önümüzdeki hafta" yazın.
3. **Ne zaman** altında **Bir kez**'i seçip tarih ve saati girin, ya da bir tekrar seçin: **Her saat**, **Her gün**,
   **Hafta içi** veya **Her hafta**. Başka bir saat için bir sohbette Dot'a söyleyin: "Hafta içi her gün 7:30'da
   bugünkü toplantılarımı söyle." Rutini sizin için o kurar.
4. **Ekle**'ye basın.
5. Ne zaman haber vereceğini rutinin **Düzenle** ekranındaki **Bildirimler**'den seçin.

- Rutin yalnızca Mac'iniz uyanıkken ve Dot çalışırken çalışır. Kaçırdığı saat atlanır, sonradan telafi edilmez.
- Her çalışma yeni bir sohbet açar; **Sohbet** altında **Aynı sohbet**'i seçerseniz hep aynı sohbette sürer.
- **Şimdi çalıştır** hemen başlatır. Satırındaki anahtar onu duraklatır. **Geçmiş** çalışmalarını listeler.
- **Yalnız bir şey değişince çalış** onu sessizleştirir: her satıra bir web adresi ya da "mail" yazın. Dot önce yapay
  zekâ kullanmadan onlara bakar; görevi yalnızca bir şey değiştiyse ve en geç her altıncı seferde başlatır.

## Botlar

**Bot**, bir kez kurduğunuz bir yardımcıdır: bir adı, bir işi, talimatları, kullanabileceği eylemleri, kendi modeli ve
modu vardır. Sizinle tek bir konuşma sürdürür; daha önce söylediklerinizin üstüne kurar.

1. **Sohbetler**'de yazma düğmesine uzun basıp **Yeni bot**'a dokunun.
2. Bir **Ad** verin ve **Ne yapmalı?** sorusunu bir satırla yanıtlayın: "Her sabah gelen kutuma bak ve neyin yanıt
   beklediğini söyle."
3. İsterseniz **Talimatlar**'ı boş bırakın: **Oluştur**'a bastığınızda Dot yazar.
4. Kullanabileceği eylemleri ya da **Tüm eylemler**'i seçin ve **Oluştur**'a basın.

- Botlarınız ana ekrandadır. Bir bota kendi sohbetinde yazın.
- Botun sohbet menüsündeki **Yeniden başla** boş bir sohbet açar; eskisi kalır.
- **Hazır botlar**, sık yapılan işler için önceden yazılmış botlardır.
- Tekrar tekrar istediğiniz bir iş için bot kurun. Tek seferlik bir iş için sıradan bir sohbet daha kolaydır.

## Dot'la sesli konuşmak

### Dikte

Mesaj kutusundaki mikrofona basın ve konuşun. Sözleriniz kutuya yazılır; kontrol edip gönderin. Yalnızca sesle hiçbir
şey gönderilmez. Söylediklerinizi iPhone'un kendisi yazıya döker; **Ayarlar › Ses**'te seçerseniz Mac'iniz döker. Sesi
başka kimse almaz. Dot ses kaydı saklamaz.

### Dot ile konuş

**Dot ile konuş**, bir sohbette sesli konuşmadır (sohbetin üstündeki arama düğmesi): siz konuşursunuz, Dot sesli
yanıtlar; iş gerektiren şey sohbette bir görev olur.

- Mac'te Dot Pair'den (**Dot ile konuş**) açın. Apple'ın kendi çipli bir Mac (M1 veya
  sonrası) ve **Ayarlar › Yapay zekâ hizmetleri**'nde bir Google AI Studio anahtarı gerekir.
- **Konuşurken mikrofonun duyduğu Google'a gider**; işle ilgili kısa satırlar da seslendirilmek üzere oraya gider.
  Google'ın ücretsiz katmanında Google bunları ürünlerini geliştirmek için kullanabilir.
- Konuşmayı bitirmek görevi durdurmaz: yanıtı sohbette bekler. Görevi **Durdur** durdurur.

Bir yanıtı sesli dinlemek için yanıtı basılı tutup **Sesli oku**'yu seçin.

## Bir şey ters gittiğinde

### Durdurmak

- **Tek bir görev:** sohbetindeki **Durdur**.
- **Her şey:** telefonun Ayarlar'ındaki **Her şeyi durdur**. Bütün görevleri bitirir ve **Durdurmayı kaldır**'a basana
  kadar hiçbir rutin başlamaz.
- Durdurmak olanı geri almaz. Giden bir mesaj gitmiştir.

### Geri almak

**Değişiklikler ve dosyalar** altındaki **Geri al**, görevin dosyalarını eski haline getirir. Önce görevin bitmesini
bekler.

- Yalnızca dosyalar geri gelir. Gönderilen mesajlar, paylaşımlar ve sitelerdeki değişiklikler olduğu gibi kalır.
- Görevden sonra sizin değiştirdiğiniz bir dosya, bıraktığınız gibi kalır.

### Nereye bakmalı?

- **Sohbet:** yanıt, adımları ve **Değişiklikler ve dosyalar**.
- **Model yok:** **Ayarlar › Yapay zekâ hizmetleri**'nden düzeltin ya da sohbetin ayarlarından bir model seçin.
- **Telefon Dot'a ulaşamıyor:** Mac'teki Dot Pair neyin kaldığını gösterir. Mac uyanık, Tailscale de ikisinde açık
  ve oturumu açık olmalı.
- **Bir rutin çalışmadı:** **Zamanlanmış görevler**'deki satırı en son ne zaman çalıştığını ve neden atladığını söyler.
- **Başka bir şey:** Dot Pair, Dot'un neden yanıt vermediğini söyler ve yeniden başlatabilir; telefondaki **Ayarlar ›
  Bakım**'da tanılama durur.

### Dot istemediğiniz bir şey yaptıysa

1. Durdurun.
2. Adımlarını okuyun.
3. Dosyaları geri alın.
4. Dot'un geri alamadığını, örneğin gönderilmiş bir mesajı, elle düzeltin.
5. Bir dahaki sefere sorması için daha sıkı bir mod seçin ya da **Ayarlar › Erişim › Dot nasıl sorar**'a bir kural
   ekleyin.

## Gizlilik, açık sözlerle

- **Dot, onu yapanlara hiçbir şey göndermez**: kullanım sayısı yok, çökme raporu yok. Uygulama GitHub'a yeni sürüm
  olup olmadığını sorduğunda bu istek sizden hiçbir şey taşımaz.
- **Yapay zekâ hizmeti işi görür.** Bir görevi yapmak için Dot yapay zekâ modeline isteğinizi, konuşmayı ve okuduklarını
  (dosyalar, sayfalar, ekran görüntüleri) gönderir. Varsayılan olarak bu, Ollama üzerinden bir bulut modelidir; yani
  Mac'inizden çıkar. Mac'te kalsın istiyorsanız sohbetin ayarlarında Mac'inizde çalışan bir model seçin.
- **Bağladığınız her şey kendi payını alır.** E-posta hizmetiniz, Dot'un girdiği bir site ya da bir arama motoru,
  Dot'un ona gönderdiğini alır.
- **Ses:** Mac'in yazıya dökebildiği yerde dikte Mac'inizde kalır. **Dot ile konuş** açıkken sesi Google'a gönderir.
- **Parolalar ve kartlar:** Dot'un bir sayfadan okudukları, **Yalnızca ödemede sor** dışında parola ve kart
  alanlarını içermez. **Yalnızca ödemede sor** ve **Serbest mod** bazı güvenlik denetimlerini atlar; onları
  güvendiğiniz işler için kullanın.
- **Dot'a kim ulaşabilir:** Dot bu Mac'te ve kendi Tailscale ağınız üzerinden telefonlarınızda yanıt verir. Genel
  internette değildir.
- **macOS izinleri** (mikrofon, ekran kaydı, erişilebilirlik) **Sistem Ayarları › Gizlilik ve Güvenlik**'te sizin
  vereceğiniz izinlerdir.

## Daha fazlası (İngilizce)

- [Getting started](index.md) ve [Project overview](overview.md): kurulum ve gereksinimler.
- [Autonomy](autonomy.md) ve [Safety and privacy](safety.md): bütün modlar ve Mac'ten çıkan her şey.
- [Memory and schedules](memory-and-schedules.md) ve [Bots](agents-and-campaigns.md): rutinler ve botların tamamı.
- [Dot on the phone](phone.md): Tailscale, eşleme ve iPhone uygulaması.
- [Status and known limits](limits.md): Dot'un henüz yapmadıkları.
