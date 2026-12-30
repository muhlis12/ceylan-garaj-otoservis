# Ceylan Garaj V2 — güncelleme notları
## Değişenler
- Tek yetki kaynağı: aktif şube üyeliği (ADMIN/MANAGER, TECH/WASH). Süper kullanıcı ayrı Django yönetim konsolundan şube ve üyelikleri düzenleyebilir.
- Usta: iş başlatma, not, hizmet, kalfa, fiyat göstermeden aramalı parça ekleme/silme, admin onayına gönderme. Dış temin seçeneği stok giriş ve çıkış hareketini birlikte yazar.
- Admin: iş emri, birim alış/maliyet ve satış, geri gönderme, tek tahsilat, teslim fişi, kasa gelir/gideri, işlem kayıtları.
- Stok: pozitif adet/tutar doğrulaması, şubeye göre kapsam, boş SKU ile birden çok ürün, maliyet anlık görüntüsü (eski satırlarda maliyet yoksa mevcut ürün maliyeti).
- Kârlılık: gelir bir iş emri başına bir defa toplanır; rapor brüt gelir eksi parça maliyetidir, işçilik maliyeti ve genel giderleri içermez. Kasa raporu ise kayıtlı hareketleri gösterir.
- Plaka geçmişi ve hızlı yeni iş emri, garanti notu, bakım tarihi, kalfa özeti, kritik stok, işletme fiş/logosu/Instagram ayarı, 58/80 mm HTML ve A5 PDF, PWA özel sayfa önbelleği temizliği, bildirim sağlayıcı çağrısı.
- Yedekleme komutu eklendi; otomatik çalışma için sunucuda zamanlayıcı kurulmalıdır. 17 Django senaryosu, temiz SQLite migration ve SQLite yedekleme testi geçti. Üretim PostgreSQL ve fiziksel yazıcı testi henüz yapılmadı.

## Üretimde veri güvenliği ve kurulum
Bu değişiklikler yeni migration içerir. ÖNCE mevcut PostgreSQL/SQLite ve medya yedeğini alın. Gerçek üretim verisi veya .env dosyası repoya konmamalı. Eski iş emirleri, müşteri ve stok kayıtları korunur. Önceden ödenmiş kayıtlar için sahte geçmiş kasa hareketi yaratılmaz. Eski maliyet kaydı olmayan parçalarda rapor mevcut maliyeti kullanır.

1. Önerilen dalı inceleyin ve bir test/staging veritabanında doğrulayın. Sunucunun gerçek çalışma dizini, Python sanal ortamı ve systemd EnvironmentFile dosyasını kontrol edin; mevcut .env ve servis bağlantılarını değiştirmeyin. Django 5.2 ve qrcode kurulacak.
2. Tek aktif şubede yalnızca açık ADMIN/USTA grubuna sahip ve daha önce hiç üyeliği olmayan kullanıcılar migration ile o şubeye bağlanır. Birden fazla şubede grup tek başına yetki vermez. Eski aktif üyelikler aynen korunur; çelişkiler varsa Django yönetim konsolunda düzeltin. Süper kullanıcı erişimi için şube üyeliği gerekmez, ancak işletme paneli aktif şube gerektirir.
3. Yedek alındıktan sonra, üretimde kullanılan sanal ortam ve gerçek DB ayarlarıyla:
   - `python -m pip install -r requirements.txt`
   - `python manage.py check`
   - `python manage.py migrate --plan`
   - `python manage.py migrate`
   - `python manage.py collectstatic --noinput`
   - Doğru Gunicorn/systemd servisinde restart ve durum kontrolü.
4. Yönetici ve usta ile ayrı ayrı giriş, yeni iş emri, parça, onay, fiyat, ödeme, fiş ve kasa akışını deneme kaydıyla doğrulayın. Önce test/staging ortamında yapın.
5. HTTPS yapılandırması ve güvenli SECRET_KEY, DEBUG=0, ALLOWED_HOSTS, güvenli proxy başlıkları üretim ortamında kontrol edilmeli. Şubeye ait hassas medya dosyaları herkese açık Nginx dizininden sunulmamalı. İşletme logoları kamuya gösterilebilen görsellerdir.
6. Termal yazıcıda 58/80 mm rulo, gerçek boyut/%100, kenar boşluğu yok ve doğru kağıt genişliği kullanın. Fiziksel son satır kağıt içinde kalırsa yazıcı sürücüsünün feed/cut ayarı da gerekir. A5 PDF için sunucuya DejaVu Sans veya eşdeğer Türkçe Unicode TTF fontu kurulmalı.

## Yedek komutu
Uygulama ile aynı DB ayarlarını ve sanal ortamı kullanarak:
```bash
python manage.py backup_garage --directory /var/backups/ceylan_garaj
```
PostgreSQL için pg_dump kurulu ve sunucu sürümüyle uyumlu olmalıdır. Bu komut DB'yi yedekler, medya dosyalarını ve .env'yi yedeklemez. Zamanlayıcı kurulumu, şifreli harici kopya ve geri yükleme testi ayrıca yapılmalıdır.

## Henüz ayrı geliştirme gerektirenler
Parçalı/veresiye tahsilat ve tam cari muhasebe, kabul hasar görselleri, dışa otomatik bakım WhatsApp/SMS hatırlatması (onaylı Meta şablonları/gerçek SMS sağlayıcısı), tam alış-satış stok değerleme, gerçek yedek zamanlayıcısı ve üretim doğrulaması. Yeni akış mevcut ödeme-zorunlu teslim kuralını korur; geçmiş ödenmemiş teslimler için sonradan tahsilat mümkündür.
