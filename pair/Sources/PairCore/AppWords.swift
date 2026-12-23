/// The words of "Connected apps" (item 3881). What the engine says of a service or a refusal stays in its own words.
public struct AppWords: Equatable, Sendable {
    public let title: String
    public let search: String
    public let addAnother: String
    public let added: String
    public let onlyHere: String
    public let nothingFound: String
    public let ready: String
    public let leftOut: String
    public let trying: String
    public let signingIn: String
    /// `%@` is how many actions the app offers.
    public let actions: String
    public let openSignIn: String
    public let connect: String
    public let tryAgain: String
    public let connectAgain: String
    public let runsOnMac: String
    public let keptOnMac: String
    public let whereToGet: String
    public let ownClient: String
    public let clientID: String
    public let clientSecret: String
    public let scopes: String
    public let redirect: String
    public let copy: String
    public let name: String
    public let nameRule: String
    /// `%@` is the name typed, which an app added already has.
    public let replaces: String
    public let address: String
    public let add: String
    public let removeAsk: String
    public let removeElsewhereAsk: String
    public let setElsewhere: String
}

public let englishAppWords: AppWords = AppWords(
    title: "Connected apps",
    search: "Search",
    addAnother: "Add another",
    added: "Added",
    onlyHere: "Only this Mac can add these",
    nothingFound: "Nothing found",
    ready: "Ready",
    leftOut: "Not connected",
    trying: "Trying…",
    signingIn: "Waiting for your sign-in",
    actions: "Actions: %@",
    openSignIn: "Open the sign-in page",
    connect: "Connect",
    tryAgain: "Try again",
    connectAgain: "Connect again",
    runsOnMac: "This command runs on your Mac, outside the sandbox:",
    keptOnMac: "Dot keeps what you type here on this Mac.",
    whereToGet: "Where to get one",
    ownClient: "Use your own OAuth client",
    clientID: "Client ID",
    clientSecret: "Client secret, if it has one",
    scopes: "Scopes, separated by spaces (optional)",
    redirect: "Redirect address to register",
    copy: "Copy",
    name: "Name",
    nameRule: "Lowercase letters, digits and dashes.",
    replaces: "“%@” is added already. Add puts this one in its place and may forget its sign-in.",
    address: "Web address or command",
    add: "Add",
    removeAsk: "Tasks that start after this cannot use it, and Dot forgets its address and its sign-in.",
    removeElsewhereAsk: "Dot stops using it. The program it came from keeps it.",
    setElsewhere: "It is set up in Dot's settings file or by a plugin: change it there."
)

public let turkishAppWords: AppWords = AppWords(
    title: "Bağlı uygulamalar",
    search: "Ara",
    addAnother: "Başka ekle",
    added: "Eklenenler",
    onlyHere: "Yalnız bu Mac'ten eklenebilenler",
    nothingFound: "Bir şey bulunamadı",
    ready: "Hazır",
    leftOut: "Bağlanamadı",
    trying: "Deneniyor…",
    signingIn: "Oturum açmanı bekliyor",
    actions: "Eylem sayısı: %@",
    openSignIn: "Oturum açma sayfasını aç",
    connect: "Bağlan",
    tryAgain: "Yeniden dene",
    connectAgain: "Yeniden bağlan",
    runsOnMac: "Bu komut Mac'inde, korumalı alanın dışında çalışır:",
    keptOnMac: "Buraya yazdığını Dot bu Mac'te tutar.",
    whereToGet: "Nereden alınır",
    ownClient: "Kendi OAuth istemcini kullan",
    clientID: "İstemci kimliği",
    clientSecret: "İstemci gizli anahtarı, varsa",
    scopes: "İzin kapsamları, boşlukla ayrılmış (isteğe bağlı)",
    redirect: "Kaydedilecek yönlendirme adresi",
    copy: "Kopyala",
    name: "Ad",
    nameRule: "Küçük harf, rakam ve tire.",
    replaces: "“%@” zaten ekli. Eklersen onun yerine bu geçer, oturum bilgisi de silinebilir.",
    address: "Web adresi ya da komut",
    add: "Ekle",
    removeAsk: "Bundan sonra başlayan görevler onu kullanamaz; Dot adresini ve oturum bilgisini unutur.",
    removeElsewhereAsk: "Dot onu kullanmayı bırakır. Geldiği programda kalır.",
    setElsewhere: "Dot'un ayar dosyasında ya da bir eklentide kurulu: oradan değiştir."
)
