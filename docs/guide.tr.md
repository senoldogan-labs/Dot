# Dot rehberi

[English](guide.md) · Türkçe

Dot, Mac'inizde çalışan bir yardımcıdır. Ne istediğinizi gündelik sözlerle söylersiniz, Dot da yapar: dosya okur ve
yazar, uygulama açar, tarayıcı kullanır; bağladığınızda e-postanız ve takviminizle de çalışır. Attığı her adımı yazar
ve önemli adımlardan önce size sorar.

macOS 26 veya sonrası olan bir Mac ile iOS 26 veya sonrası olan bir iPhone gerekir. Dot için hesap açmanız gerekmez; ama
Tailscale ve seçeceğiniz yapay zekâ hizmeti hesap ister, bazı hizmetler kullanım ücreti de alır. Terminal kurulumda,
sonrasında ise yalnızca arıza ararken gerekir.

**Başlamadan önce:** iPhone uygulaması App Store'da yok. Ya deneme sürümüne bir davetiniz ya da uygulamayı sizin için
derleyebilecek bir geliştirici gerekir. Uygulama olmadan bu rehberi tamamlayamazsınız.

## Dot nedir?

- **Yalnızca yanıt vermez, iş yapar.** Dot bir dosyayı değiştirebilir, bir sayfada tıklayabilir, e-posta
  gönderebilir. Bu yüzden bazı adımlardan önce sorar.
- **İki pencere.** Dot ile iPhone uygulaması **Dot Next**'te konuşursunuz. Mac'teki **Dot Pair** telefonu eşleştirir ve
  yalnızca Mac'ten ayarlanabilen şeyleri barındırır. İşi Mac yapar.
- **Sohbetler, zamanlanmış görevler ve botlar.** Sohbet, bir konuşmayı ve içindeki görevleri tutar. Zamanlanmış görev,
  Dot'un seçtiğiniz saatte çalıştırdığı bir istektir. Bot, bir tür iş için kurduğunuz yardımcıdır.
- **Okuyabileceğiniz bir kayıt.** Her adım, ne yaptığı ve ne sonuç aldığıyla birlikte saklanır.
- **Durdurmak sizin elinizde.** Bir görevi kendi sohbetinde, her şeyi Dot Pair'deki **Tümünü durdur** ile durdurursunuz.
- **Bir insan değil.** Emin görünse de yanılabilir. Önemli olanı kontrol edin.

## Kurulumdan ilk yanıta

### Dot'u Mac'e kurun

1. **Terminal**'i açın (⌘ Boşluk'a basın, Terminal yazın, Return'e basın). Başka araçları kuran ücretsiz bir araç olan
   Homebrew sizde yoksa önce [brew.sh](https://brew.sh) adresindeki komutla kurun, sonunda yazdığı "Next steps"
   satırlarını da çalıştırın.
2. `xcode-select --install` komutunu çalıştırıp kurulumun bitmesini bekleyin. Araçların zaten kurulu olduğunu söylerse
   devam edin.
3. Şu satırları tek tek yapıştırın:

   ```sh
   brew install uv ripgrep
   uv python install 3.13
   git clone https://github.com/senoldogan-labs/Dot.git
   cd Dot
   ```

   Dot tarayıcı kullansın istiyorsanız [Google Chrome](https://www.google.com/chrome/)'u da kurun.
4. Dot'un yapay zekâsının nereden geleceğini seçin. *Model*, düşünen yapay zekâdır.
   - **Ollama**: [ollama.com](https://ollama.com)'dan indirilen, modelleri Mac'inizde ya da kendi bulutunda çalıştıran
     ücretsiz bir uygulama. Kurup açın, sonra bir model indirin. Bulut modeli için `ollama signin`, ardından
     `ollama pull glm-5.3-flash:cloud` komutunu çalıştırın.
   - Ya da Google AI Studio (günlük sınırlar içinde ücretsiz), OpenAI, Anthropic, OpenRouter veya OpenCode Go'dan bir
     anahtar. *Anahtar*, hizmetin sitesinden kopyaladığınız uzun bir koddur; Mac'inizde kalır ve yalnızca o hizmete
     gider.
5. `uv run dotx setup` komutunu çalıştırın. Önce hizmeti, sonra modeli sorar: numarasını yazıp Return'e basın. Bitince
   Dot arka planda çalışır ve her oturum açışınızda yeniden başlar.
6. Aynı klasörde `pair/install.sh` komutunu çalıştırın. **Dot Pair**'i Uygulamalar'a koyar ve açar. Dot Pair bir izin
   gerektiğini söylerse **İzin ver**'e basın ve Sistem Ayarları'nda açın.

### Dot Next'i iPhone'a kurun

Dot Next deneyseldir ve App Store'da yoktur. TestFlight grubuna davet edildiyseniz (TestFlight, Apple'ın deneme
sürümleri uygulamasıdır) oradan **Dot Next Agent**'ı kurun. Edilmediyseniz uygulamayı Mac'te Xcode ve kendi Apple
geliştirici hesabınızla derlersiniz. Proje, yapanın Apple ekibine ayarlıdır; bu yüzden önce `ios/project.yml` içine
kendi ekibinizi ve uygulama kimliklerinizi yazın, sonra `ios/README.md`'deki "Install from Xcode" bölümünün 1-3.
adımlarını izleyin. Bu kısım bir geliştirici işidir.

### İkisini eşleştirin

iPhone, Mac'inize **Tailscale** üzerinden ulaşır: kendi cihazlarınızı birbirine özel olarak bağlayan ücretsiz bir
uygulama.

1. Dot Pair'de karekod (QR kodu) çıkana kadar gösterdiği düğmelere sırayla basın: **Tailscale'i kur**, **Tailscale'i
   aç** (orada oturum açın), **Kur**, **Dot'u yeniden başlat**. Tailscale önce HTTPS isterse Dot Pair bunu söyler:
   **HTTPS'i aç**'a basın, Tailscale'in sayfasında açın, sonra yeniden **Kur**'a basın.
2. iPhone'a Tailscale'i kurun ve aynı hesapla oturum açın.
3. Dot Next'i açın, **Mac'indeki kodu tara**'ya dokunun, kamerayı koda tutun, sonra **Bu Mac ile eşleştir**'e dokunun.
4. Dot Pair **Eşleşti** der. Bir kod tek kez ve on dakika geçerlidir; **Yeni kod** yenisini üretir.

- Telefon, Mac açık ve uyanıkken Dot'a ulaşır. iPhone'daki **Ayarlar › Cihazlar**'da bulunan **Şarj olurken Mac'i uyanık
  tut**, Mac prize takılıyken işe yarar; kapağı kapalı bir MacBook yine de uyur.
- Bir telefonu kaldırmak için Dot Pair'de **Telefonlar** altında yanındaki eksi düğmesine, sonra **Kaldır**'a basın;
  oturumu hemen kapanır.

### İlk sohbet

1. Dot Next'te **Sohbetler**'de yazma düğmesine (kalem) dokunun. Dot ile sohbetiniz açılır.
2. **Dot'a yaz** kutusuna "Hafta sonu gezisi için bir bavul listesi hazırla" yazın ve gönderin.
3. Dot önce bir soru sorabilir; kartta yanıtlayın. Çalışırken adımlarını görmek için mesajınızın altındaki satıra
   dokunun.
4. Aynı kutuda devam edin: "Kabin bagajına sığsın." Dot konuşmayı hatırlar.
5. Dot'a bir belge ya da resim vermek için **+**'ya basıp **Dosyalar** ya da **Fotoğraflar ve videolar**'ı seçin.

Dot çalışırken uygulamayı kapatabilirsiniz; yanıt sohbette sizi bekler.

## İş istemek

İstediğiniz sonucu, nerede olacağını ve neyin olmaması gerektiğini söyleyin:

- "Gelen kutumdaki otel onayını bul ve giriş saatini söyle."
- "Kütüphanenin sitesini aç ve cumartesi saatlerine bak."
- "Bu e-postaya bir yanıt taslağı yaz, ama gönderme."

Önce Dot'un ihtiyaç duyduklarını bağlayın:

- **E-posta:** Dot Pair'de **Bu Mac'te ayarla › E-posta**. Google ya da Microsoft e-postasını bağlamak geliştirici
  işidir: önce onların sitesinde kendi uygulamanızı kaydetmeniz gerekir ([Connect apps](extending.md), İngilizce). İlk
  sohbet için gerekmez.
- **Diğer uygulamalar:** iPhone'da **Ayarlar › Uygulamaları bağla**. Anahtar ya da komut isteyen bir uygulama Dot
  Pair'den eklenir: **Bu Mac'te ayarla › Bağlı uygulamalar**.
- **Kayıtlı parolalar:** Dot Pair'de **Bu Mac'te ayarla › Kayıtlı parolalar** bir CSV dosyasından içe aktarır.
- **Sizin hakkınızda:** **Ayarlar › Erişim › Bellek › Dot'a kendinden bahset**, örneğin "Bana Türkçe yanıt ver", sonra
  **Kaydet**.

### Dot çalışırken

- Son mesajın altındaki satır, Dot'un şu an ne yaptığını söyler.
- Mesaj kutusundaki durdurma düğmesi ya da sohbetin **⋯** menüsündeki **Görevi durdur** görevi bitirir. Yapılmış olan
  yapılmış kalır.
- Dot çalışırken mesaj gönderirseniz hemen göreve katılır. Görevle ilgisi olmayan bir istek ise ayrı bir görev
  başlatır.
- Dot tarayıcısını kullanırken küçük bir canlı görüntü çıkar. Dokunun, sayfayı kendiniz kullanmak için **Devral**'a
  basın; **Geri ver** geri verir.

### Bittiğinde

- Yanıt son mesajdır. Arkasındaki adımları görmek için **Ayarlar › Sohbet › Çalışma süresini göster**'i açın, sonra
  **… çalıştı** satırına dokunun.
- Görev dosya değiştirdiyse sohbetin **⋯** menüsünde **Değişiklikler ve dosyalar**'a, sonra **Değişiklikler**'e
  dokunun. Ne değiştiğini okumak için bir dosyaya dokunun, geri almak için **Geri al**'a basın.
- Yarıda kalan bir görevde **Yeniden dene** vardır: yanıt ve sonrasında gelenler sohbetten çıkar. **Dosya değişikliklerini
  geri al ve dene** dosyaları da geri alır.
- Kendi mesajınızı basılı tutunca **Buradan düzenle**, bir yanıtı basılı tutunca **Buradan yeni sohbet** çıkar: bu
  sohbeti o yanıta kadar taşıyan yeni bir sohbet. Her sohbet **Sohbetler**'de kalır.

### Dot'un size ihtiyacı olduğunda

Bazı adımlar sizindir: bir parola, "insan olduğunuzu kanıtlayın" denetimi, macOS'un istediği bir izin. Dot durur ve
adımı size bırakır. Mac'inizde yapın, sonra **Yaptım**'a ya da **Bu adımı atla**'ya dokunun.

## Dot önce neyi sorar?

### Soru kartı

Bir adım onayınızı gerektirdiğinde sohbette Dot'un ne yapmak istediği, **Bir kez izin ver** ve **Reddet** düğmeleriyle
görünür. Bazı adımlarda **Her zaman izin ver** de vardır; o tür adımlar o sohbette sorulmadan yapılır.

**Ayarlar › Erişim › Dot nasıl sorar**'da, **Kurallar** altındaki **Kural ekle** kendi sözlerinizi alır, örneğin "bir
dosyayı silmek". **Önce bana sor** ya da **Bana bırak**'ı seçin, Dot'un ne anladığını okuyun, sonra **Ekle**'ye basın.

### Modlar

Her sohbetin bir onay modu vardır. Mesaj kutusunda modelin adına, sonra **Onaylar**'a dokunun.

| Mod | Anlamı |
| --- | --- |
| **Denetimli** | Her değişikliği siz onaylarsınız: dosyalar, komutlar, tıklamalar, mesajlar. |
| **Düzenlemeleri kabul et** | Varsayılan. Düzenlemeler ve gündelik işler yapılır; gerisini Dot size sorar. |
| **Otomatik** | İkinci bir yapay zekâ, istediklerinize bakarak sizin yerinize yanıtlar. Yalnızca emin olmadığı şeyler ve Dot'un kendi dosyaları size sorulur. |
| **Yalnızca ödemede sor** | Dot yalnızca ödemeden önce sorar. Gerisi yapılır; kayda, normalde neden soracağını yazar. |

Dot'un ne yaptığını öğrenirken **Denetimli** iyi bir başlangıçtır.

### Serbest mod

**Serbest mod**, bütün sohbetler için tek bir anahtardır: **Ayarlar › Erişim › Dot nasıl sorar**. Başta kapalıdır.
Açıkken sohbetin modu ne olursa olsun hiçbir görev size ödeme dışında bir şey sormaz: Dot sizin için e-posta ve mesaj
gönderir, paylaşım yapar ve normalde neden soracağını kayda yazar. Sesle başlattığınız bir görev yine aşağıdaki gibi bekler. Açarken
Face ID ya da parolanız istenir.

### Ödemeler her zaman sizi bekler

**Dot, ödeme olduğunu anladığı her işlemden önce onayınızı bekler; her modda, Serbest modda da. Hiçbir kural bunu
kapatamaz.**

- Ödeme düğmelerini ve adından ödeme yaptığı anlaşılan araçları tanır. Başka yoldan ödeme yapan bir komut ya da betik
  gözden kaçabilir; **Yalnızca ödemede sor** ve **Serbest mod**'da bir görev bu korumayı aşabilir. Bu ikisini yalnızca
  güvendiğiniz işler için kullanın.
- Dokunmak yetmez: iPhone'unuzda Face ID ya da Touch ID ile onaylarsınız. İlk eşlediğiniz telefon buna
  hazırdır; sonradan eşlenen bir telefonu önce ilk telefondan, **Ayarlar › Cihazlar**'da onaylarsınız.
- Kimse yanıtlamazsa ödeme yapılmaz.

### Sesle başlatılan görevler

**Dot ile konuş**'la başlattığınız bir görev, mesaj ya da e-posta göndermeden, paylaşım yapmadan, yayımlamadan ya da
silmeden önce ekrana dokunmanızı bekler; her modda, Serbest modda da. Mikrofon odadaki her sesi duyar; bu son adım bu
yüzden sizindir. Onay asla sesle verilmez.

## Zamanlanmış görevler

**Zamanlanmış görev**, Dot'un sonra çalıştırdığı bir istektir; bir kez ya da tekrar tekrar: cuma özeti, sabahları bir
siteye bakış. Bir sohbette Dot'a söylemeniz de yeter: "Hafta içi her gün 7:30'da bugünkü toplantılarımı söyle."

1. **Ayarlar › Zamanlanmış görevler**'i açın ve **Yeni zamanlanmış görev**'e basın.
2. Bir **Ad** verin ve isteği **Dot'un yapacağı** altına yazın. Her seferinde aynı sözler çalışır; "bu hafta" değil,
   "önümüzdeki hafta" yazın.
3. **Ne zaman** altında ne sıklıkta ve saat kaçta olacağını seçin.
4. **Her çalıştırma için** altındaki **Bildirimler** ne zaman haber vereceğini belirler: **Her zaman bildir**,
   **Yalnızca başarısız olursa veya bana ihtiyaç duyarsa** ya da **Hiç bildirim gönderme**.
5. **Ekle**'ye basın.

- Görevin zamanında başlaması için Mac uyanık ve Dot açık olmalıdır. Mac uyurken birkaç çalışma kaçtıysa yalnızca en yenisi, 12
  saatten eski değilse, geç başlar; gerisi atlanır. Tek seferlik bir görev ne kadar geç olsa da çalışır.
- Her çalışma yeni bir sohbet açar; **Sohbet** altında **Aynı sohbet**'i seçerseniz hep aynı sohbette sürer.
- Satırındaki anahtar onu duraklatır. Menüsünde **Şimdi çalıştır** ve **Geçmiş** vardır.
- **Yalnız bir şey değişince çalış** onu sessizleştirir: her satıra bir web adresi, "mail" ya da "github" yazın. Dot
  önce
  yapay zekâ kullanmadan onlara bakar; görevi yalnızca bir şey değiştiyse ve en geç her altıncı seferde başlatır.

## Botlar

**Bot**, bir kez kurduğunuz bir yardımcıdır: bir adı, bir işi, talimatları ve kullanabileceği eylemleri vardır. Sizinle
tek bir konuşma sürdürür; daha önce söylediklerinizin üstüne kurar.

1. **Sohbetler**'de yazma düğmesini basılı tutun, sonra **Yeni bot**'a dokunun.
2. Bir **Ad** verin ve **Ne yapmalı?** sorusunu bir satırla yanıtlayın: "Her sabah gelen kutuma bak ve neyin yanıt
   beklediğini söyle."
3. **Talimatlar**'ı boş bırakıp **Oluştur**'a dokunun: Dot yazar. Okuyun, sonra yeniden **Oluştur**'a dokunun.

- Botlarınız **Sohbetler**'dedir. Bir bota kendi sohbetinde yazın.
- Botun **⋯** menüsündeki **Yeniden başla** boş bir sohbet açar; eskisi kalır.
- Yeni bot sayfasının üstündeki **Şablondan başla**, sık yapılan işler için önceden yazılmış botları sunar.
- Botun profilinde, neler yapabileceğini sınırlayan **Eylemler** vardır.
- Tekrar tekrar istediğiniz bir iş için bot kurun. Tek seferlik bir iş için sıradan bir sohbet daha kolaydır.

## Dot'la sesli konuşmak

### Dikte

Mesaj kutusundaki mikrofona dokunup konuşun, sonra onay işaretine basın. Sözleriniz kutuya yazılır; kontrol edip
gönderin. Yalnızca sesle hiçbir şey gönderilmez. Sözleri iPhone kendisi yazıya döker, ses telefondan çıkmaz;
**Ayarlar › Ses**'te seçerseniz bunu Mac'iniz yapar. Dot ses kaydı saklamaz.

### Dot ile konuş

**Dot ile konuş**, bir sohbette sesli bir konuşmadır: siz konuşursunuz, Dot sesli yanıtlar; iş gerektiren şey sohbette
bir görev olur.

- Dot Pair'de **Bu Mac'te ayarla › Dot ile konuş** ile açın. Apple çipli bir Mac (M1 veya sonrası) ve
  iPhone'da **Ayarlar › Yapay zekâ hizmetleri**'ne eklenmiş bir Google AI Studio anahtarı gerekir.
- Sonra bir sohbetin üstündeki telefon düğmesine dokunun (**Dot ile sesli görüş**). Arama ekranında **Sessize al** ve
  **Bitir** vardır.
- **Konuşurken mikrofonun duyduğu Google'a gider**; işle ilgili kısa satırlar da seslendirilmek üzere oraya gider.
  Google'ın ücretsiz katmanında Google bunları ürünlerini geliştirmek için kullanabilir.
- Siz ve Dot ne derseniz konuşurken sohbette görünür ve orada kalır.
- Aramayı bitirmek görevi durdurmaz: yanıtı sohbette bekler. Görevi mesaj
  kutusundaki durdurma düğmesi durdurur.

Bir yanıtı sesli dinlemek için basılı tutup **Sesli oku**'yu seçin.

## Bir şey ters gittiğinde

### Durdurmak

- **Tek bir görev:** sohbetindeki durdurma düğmesi.
- **Her şey:** Dot Pair'de **Tümünü durdur**, sonra onaylayın. Bütün görevleri bitirir; iPhone'da **Ayarlar**'ın en
  altındaki **Durdurmayı kaldır**'a dokunana kadar yeni hiçbir şey başlamaz.
- Durdurmak olanı geri almaz. Giden bir mesaj gitmiştir.

### Geri almak

**Değişiklikler** altındaki **Geri al**, en yeni görevin bir dosyasını, görev bittikten sonra eski haline getirir.

- Yalnızca dosyalar geri gelir. Gönderilen mesajlar, paylaşımlar ve sitelerdeki değişiklikler olduğu gibi kalır.
- Görevden sonra sizin değiştirdiğiniz bir dosya, bıraktığınız gibi kalır.

### Nereye bakmalı?

- **Sohbet:** yanıt, adımları ve **Değişiklikler**.
- **Model yanıt vermiyor:** **Ayarlar › Yapay zekâ hizmetleri**'nde anahtarı denetleyin ya da mesaj kutusunda başka bir
  model seçin.
- **Telefon Dot'a ulaşamıyor:** Dot Pair'i açın; neyin eksik olduğunu söyler. Mac uyanık, Tailscale de ikisinde oturumu
  açık olmalı.
- **Zamanlanmış bir görev çalışmadı:** **Zamanlanmış görevler**'deki satırı neden atlandığını söyler.
- **Başka bir şey:** Dot Pair, Dot'un çalışıp çalışmadığını söyler. Terminal'de, Dot klasöründe `uv run dotx doctor`
  neyin yanlış olduğunu ve nasıl düzeltileceğini anlatır. Günlükler için **Ayarlar › Genel › Geliştirici modu**'nu
  açın, sonra **Ayarlar › Bakım › Tanılama**'ya girin.

### Dot istemediğiniz bir şey yaptıysa

Durdurun, adımlarını okuyun ve dosyaları geri alın. Dot'un geri alamadığını, örneğin gönderilmiş bir mesajı, elle
düzeltin. Sonra bir dahaki sefere sorması için daha sıkı bir mod seçin ya da bir kural ekleyin.

## Gizlilik, açık sözlerle

- **Dot, onu yapanlara hiçbir şey göndermez**: kullanım sayısı yok, çökme raporu yok.
- **Yapay zekâ hizmeti, yaptırdığınız işi görür ve okur.** Bir görevi yapmak için Dot yapay zekâ modeline isteğinizi, konuşmayı ve okuduklarını
  (dosyalar, sayfalar, ekran görüntüleri) gönderir. Mac'inizde çalışan bir model seçmediyseniz bu bilgiler Mac'inizden
  çıkar. Modeli mesaj kutusunda seçersiniz.
- **Bağladığınız hizmetler, kendilerine gönderileni görür.** E-posta hizmetiniz, Dot'un girdiği bir site ya da bir arama motoru,
  Dot'un ona gönderdiğini alır.
- **Ses:** dikte iPhone'unuzda ya da Mac'inizde kalır. **Dot ile konuş** açıkken sesi Google'a gönderir.
- **Parolalar ve kartlar:** Dot'un bir sayfadan okudukları, **Yalnızca ödemede sor** dışında parola ve kart
  alanlarını içermez. **Yalnızca ödemede sor** ve **Serbest mod** bazı güvenlik denetimlerini atlar; onları
  güvendiğiniz işler için kullanın.
- **Dot'a kim ulaşabilir:** bu Mac, kendi Tailscale ağınız üzerinden eşlediğiniz telefonlar ve Dot Pair'de açarsanız
  kendi iMessage'ınız. Dot genel internette değildir.
- **macOS izinleri** (mikrofon, ekran kaydı, erişilebilirlik) **Sistem Ayarları › Gizlilik ve Güvenlik**'te sizin
  vereceğiniz izinlerdir.

## Daha fazlası (İngilizce)

- [Getting started](index.md), [Autonomy](autonomy.md) ve [Safety and privacy](safety.md): kurulum, bütün modlar ve
  Mac'ten çıkan her şey.
- [Memory and schedules](memory-and-schedules.md) ve [Bots](agents-and-campaigns.md): ikisinin tamamı.
- [Dot on the phone](phone.md) ve [Status and known limits](limits.md): eşlemenin tamamı ve Dot'un henüz yapmadıkları.
