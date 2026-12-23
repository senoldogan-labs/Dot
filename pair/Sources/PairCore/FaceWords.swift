/// The words of the card about a phone's Face ID (item 3947).
public struct FaceWords: Equatable, Sendable {
    public let title: String
    public let notTrusted: String
    /// `%@` is when the key came.
    public let waitingSince: String
    public let trust: String
    /// `%1$@` names the phones that wait, `%2$@` the phones that approve payments.
    public let approveOnPhone: String
    /// `%@` names the phones that wait.
    public let pairAgain: String
    /// `%@` names the phones that wait.
    public let noApprover: String
    /// `%@` is the phone's name.
    public let trusted: String
    public let changed: String
    public let alreadyTrusted: String
    public let notAKey: String
    public let failed: String
    /// What macOS says Dot Pair is trying to do, after its name; `%1$@` is the phone's name, `%2$@` its key's code.
    public let unlockReason: String
}

public let englishFaceWords: FaceWords = FaceWords(
    title: "Face ID",
    notTrusted: "This phone's Face ID is not trusted yet, so Dot refuses its yes. Trust it only if your phone shows this same code under Settings, Devices.",
    waitingSince: "Waiting since %@",
    trust: "Trust its Face ID",
    approveOnPhone: "%1$@ waits. Approve it in Dot Next on %2$@, under Settings, Devices, only if both phones show this same code. If that phone is gone, remove it under Phones; then you can trust the new one here.",
    pairAgain: "%@ sent a new Face ID that is not trusted yet. Remove it under Phones and pair it again; then you can trust it here.",
    noApprover: "%@ waits, and the Face ID Dot trusts belongs to no paired phone, so nothing can approve it. To start over, delete payment_keys.json in Library › Application Support › Dot on this Mac, then quit Dot on the phone and open it again.",
    trusted: "%@ is trusted now. Say yes on the phone again.",
    changed: "That phone's key changed since it was shown, so nothing was trusted. Look again.",
    alreadyTrusted: "A phone's Face ID was trusted meanwhile: approve this one on that phone.",
    notAKey: "What this phone sent is not a Face ID key, so nothing was trusted.",
    failed: "The Face ID keys could not be read or saved",
    unlockReason: "trust the Face ID of %1$@ with the code %2$@"
)

public let turkishFaceWords: FaceWords = FaceWords(
    title: "Face ID",
    notTrusted: "Bu telefonun Face ID’si henüz tanınmıyor, bu yüzden Dot onayını reddediyor. Yalnızca telefonunda Ayarlar, Cihazlar sayfasında aynı kod görünüyorsa güven.",
    waitingSince: "%@ tarihinden beri bekliyor",
    trust: "Face ID’sine güven",
    approveOnPhone: "%1$@ bekliyor. %2$@ telefonundaki Dot Next’te, Ayarlar, Cihazlar sayfasından onayla; yalnızca iki telefonda da bu kod görünüyorsa. O telefon artık yoksa Telefonlar’dan kaldır; sonra yenisine buradan güvenebilirsin.",
    pairAgain: "%@ henüz tanınmayan yeni bir Face ID gönderdi. Telefonlar’dan kaldırıp yeniden eşleştir; sonra buradan güvenebilirsin.",
    noApprover: "%@ bekliyor, ama Dot’un tanıdığı Face ID eşleştirilmiş hiçbir telefona ait değil; bu yüzden kimse onaylayamaz. Baştan başlamak için bu Mac’te Kitaplık › Application Support › Dot içindeki payment_keys.json dosyasını sil, sonra telefonda Dot’u kapatıp yeniden aç.",
    trusted: "%@ artık tanınıyor. Telefonda yeniden onayla.",
    changed: "Gösterildiğinden beri bu telefonun anahtarı değişti, hiçbir şeye güvenilmedi. Yeniden bak.",
    alreadyTrusted: "Bu sırada bir telefonun Face ID’si tanındı: bunu o telefondan onayla.",
    notAKey: "Bu telefonun gönderdiği bir Face ID anahtarı değil, hiçbir şeye güvenilmedi.",
    failed: "Face ID anahtarları okunamadı ya da kaydedilemedi",
    unlockReason: "%1$@ telefonunun %2$@ kodlu Face ID’sine güvenmek"
)
