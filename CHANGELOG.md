# Changelog

## v2.5.1 — Derin Denetim Düzeltmeleri, 3D Geometri/Kesit İyileştirmeleri ve macOS Apple Silicon (arm64) Release Desteği (2026-12-19)

### 🔧 Hesaplama Motorları & Emniyet (`core/`)
- **API 521 Tablo 4 Yangın `F` Faktörü:** `core/fire_scenarios.py` içinde *Water spray (sprinkler)* ve *Depressuring and emptying facility* faktörleri API 521 Tablo 4'e uygun olarak `1.0` yapıldı.
- **Subcooled Two-Phase (`Annex C.2.3`):** Düşük aşırı soğutma dalında `P2 >= Ps` sıkıştırılamaz sıvı akısı koruması ve `Ps < P1` / `rho9 <= rho1` doğrulamaları eklendi; subcritical buhar rejiminde `k_sub` ve `Kb` tutarlılığı sağlandı.
- **Boru Pürüzlülüğü & Çıkış Karşı Basınç Kuralları:** Ticari karbon çeliği pürüzlülüğü varsayılanı `0.0018 in` (`0.00015 ft`) olarak düzeltildi (`DEFAULT_STEEL_ROUGHNESS_IN`), Balanced Bellows çıkış limiti `%50` (API 520 §5.3.3.2.3) ile hizalandı ve `BM-13` benchmark referansı güncellendi.
- **Pilot Sıvı `Kv` & Sözleşmeler:** `Multiple Valves Required` durumunda `Kv` yakınsaması, standart çıktı anahtarları ve `NaN`/sonluluk korumaları tamamlandı.

### 🖥️ Arayüzler, API & 3D Görüntüleyici
- **React & FastAPI:** FastAPI 422 Pydantic doğrulama dizilerinin React 18'de çökmesini engelleyen `extractApiError`, 404'te bayat vanaları temizleyen `getValvesSafe`, `GasReliefForm` Balanced Bellows `set_pressure_psig` alanı, `/api/v1/fire-wetted` `get_kb`, `/api/v1/geometry/3d` geçersiz orifis `422` ve `allow_inf_nan=False` eklendi.
- **Masaüstü & Grafikler:** CoolProp `Rated Flow` güncelleme sırası, `GraphCalcWorker` tüm 5 Two-Phase rejimi + Annex B + Fire Wetted `%21` overpressure desteği, `QThread` güvenli kapanış ve `WA_DeleteOnClose` bellek düzeltmeleri uygulandı.
- **3D Geometri & Kesit:** Kesit görünümü `(+X, -Y)` ön-sağ kadranı açacak şekilde düzeltildi; ASME B16.5 Class 150 flanş tablosu, gerçek API 520 orifis çapı, `pilot_sensing_manifold` bağlantısı, tek `Poly3DCollection` Z-sorting ve kamera açısı koruması eklendi.

### 🍎 macOS Apple Silicon (`arm64` — M1 Pro+) Release Hattı
- GitHub Actions `build-macos` (`macos-latest` / `arm64`) Python 3.12 hizalaması, `numpy>=1.26,<3.0` uyumluluğu, `.app` kod imzalamanın DMG öncesi sıraya alınması ve `scripts/build_mac.sh` v2.5.x hidden-import güncellemesi tamamlandı.

## v2.5.0 — Annex B/C İki-Fazlı Motoru, Fanno Borulama, 3D Görüntüleyici, EPC Datasheet ve Güvenlik Sertleştirmesi (2026-12-07)

### 🔧 Formülasyon tutarlılığı ve yeni mühendislik çözücüleri
- **Tam API 520 Annex C İki-Fazlı Motor (`core/two_phase.py`):** Mevcut Flashing $\omega$ ve Subcooled Flashing (Annex C.2.3) yanına `Non-Flashing / Frozen (ω = α0/k)`, `Close-Boiling Analitik ω` ve `Flashing + Non-Condensable Gas (Annex C.2.2)` çözücüleri + 3 yeni FastAPI uç noktası ve rehberli 5-rejimli Masaüstü sekmesi eklendi.
- **API 526 Flanş Kodu, Rated Flow & Non-Std Orifis (`core/valve_selection.py`, `desktop/base_tab.py`):** Seçilen orifis yanında API 526 giriş×orifis×çıkış kodu (`1 D 2`..`8 T 10`), canlı Anma Debisi (Rated Flow), isteğe bağlı standart dışı orifis alanı girişi ve `Balanced Bellows Pset ≤ 50 psig` uyarısı eklendi.
- **Pilot gaz Kb:** Pilot subkritik daldaki `get_kb(..., "conventional")` araması kaldırıldı; pilot kapasite karşı basınçtan bağımsız sayıldığından Kb=1.0 varsayılır (açık mühendislik override'ı hariç).
- **Viskoz sıvı orifis yakınsama denetimi:** `core/liquid_relief.py` ve `core/valve_types.py` (pilot sıvı) döngülerinde orifis seçim yakınsaması (`Orifice_Iteration_Converged`) izlenir.
- **Subcooled flashing & Boru değerlendirmesi:** `calculate_subcooled_flashing_area_usc` USC sarmalayıcısı (`ReliefCase`) ve `pipe_id_in` ile giriş %3 / çıkış %10 kuralları (API 520-II §7.3) entegre edildi.

### 🖥️ Masaüstü, Web ve EPC Raporlama İyileştirmeleri (PyQt5, Streamlit & React)
- **Yeni Mühendislik Araçları ve Kalıcı Proje DB:** API 520 Annex B Doğrudan Sayısal Entegrasyon (`core/direct_integration.py`), Fanno sıkıştırılabilir boru kaybı (`core/piping.py`, `desktop/piping_window.py`), SQLite proje/revizyon veritabanı (`core/storage.py`, `desktop/db_window.py`), etkileşimli 3D STL/OBJ PSV görüntüleyici (`core/geometry_3d.py`, `desktop/viewer_3d.py`), otomatik 14 benchmark IQ/OQ doğrulama modülü (`core/self_test.py`, `desktop/self_test_window.py`) ve anlık birim dönüştürücü (`core/units.py`, `desktop/unit_converter_window.py`) eklendi.
- **Resmi EPC Datasheet (`desktop/report_generator.py`):** Document No., Job No., Client, PSV Tag, Revizyon/Onay imza tablosu ve mühendislik varsayımları `html.escape()` XSS korumasıyla eklendi.
- **Ergonomi ve Güvenlik Sertleştirmesi:** PyQt5 tüm sekmeler (2 sütunlu kompakt grid düzeni, `warning_banner`, orifis doluluk göstergeleri, `_start_worker` `QThread` yaşam döngüsü), Streamlit ve React Ant Design arayüzleri Swiss Industrial tasarım sistemine geçirildi; fail-closed `PSV_API_KEY`, SQLite önbellek/Pydantic `allow_inf_nan=False`, `Dockerfile` kalıcı auth ve PyInstaller `v2.5.0` paketlemesi tamamlandı.

### 🧪 Test
- Unit + API + E2E (PyQt5 offscreen, FastAPI, Streamlit, React kontratları, 5 iki-fazlı rejim ve çapraz birim matrisi) kapsamıyla toplam **274 test (274/274 geçiş)** doğrulandı.

## v2.4.0 — Standart Doğrulama Turu, Birleşik Motor ve Güvenlik Sertleştirmesi

### 🔴 Kritik hesap düzeltmeleri (kontrollü standart metinleriyle doğrulandı)
- **Yangın (unwetted) alanı:** `calculate_fire_unwetted_area` içindeki fazladan `/C` (gaz C katsayısı) bölmesi kaldırıldı. Hata, gereken alanı ~347× küçük hesaplıyordu. API 521 Eq (10) golden testi eklendi (F'=5.3116, A=67.19 in²).
- **Reaksiyon kuvveti:** `W/68·√(kT/M)` yerine API 520 Part II §5.8.2.1 Eq (1): `F = W/366·√(kT/((k−1)M)) + A·P`. İki faz açık tahliye Eq (2) eklendi.
- **Sıvı Kp:** Kp yalnızca sertifikasız yöntemde (§5.9, Eq 42) ve Figure 39 eğrisi ile uygulanır (Kp=0.6 @10%, 1.0 @25%). Sertifikalı yöntemde (§5.8, Eq 32) Kp kullanılmaz; Kd=0.65 (sertifikalı) / 0.62 (sertifikasız) ayrımı yapıldı.
- **Kv (viskozite):** API 520 10. baskı Eq (34) `Kv = (1 + 170/Re)^−0.5`; μ ≤ 100 cP için Kv=1.0. Standart örneği Re=4525 → Kv=0.982 doğrulandı.
- **Kb:** Figure 31'in 10%/16%/21% eğrileri kullanılır (eski 10%/25% yönlendirmesi kaldırıldı); 21% için Kb=1.0 (NOTE 3). 50% üzeri karşı basınçta kırpma yerine uyarı üretilir.
- **Kw:** Figure 32 eğrisi sayısallaştırıldı (20% BP → 0.971; standart örneği 0.97).

### ✅ Doğrulanan ve korunanlar
- Gaz C/F2, subkritik 735, buhar Napier 51.5 ve KN denklemleri, iki faz Annex C (ω, ηc C.15, 68.09, 0.04), yangın ıslak 21,000/34,500 ve A^0.82, termal genleşme 500 — standart metinleriyle uyumlu.

### 🧩 Birleşik hesap motoru
- `core/engine.py` (`ReliefCase`, `size_relief_case`): servis × vana tipi × sertifikasyon × senaryo yönlendirmesi tek noktada; sonuçlarda `Result_Meta` (standart baskısı, yöntem, faktör kaynağı, uyarılar) ve `Verification_Status`.
- API: yeni `POST /api/v1/size`; gaz/sıvı uç noktaları pilot ve buhar yollarını motora yönlendirir.

### 🛡️ Güvenlik ve test altyapısı
- `TestAuth.tearDown` artık yalnızca geçici dosyayı/dizini temizler; gerçek `auth.json` korunur + sentinel testi.
- `desktop/auth.py`: `PSV_AUTH_FILE` ortam değişkeni, migrasyon özyinelemesi giderildi, bozuk JSON karantinaya alınır.
- `ValidationError` artık `ValueError` türevi; API'de merkezi 422 handler; piping `except Exception` daraltıldı.
- Model/çekirdek limitleri tek kaynaktan; `p2=0` ve `p2≥p1` gibi durumlar 4xx döner.
- Streamlit: varsayılan parola ile girişte parola değişimi zorunlu, çıkış ve oturum akışı eklendi.
- FastAPI: `PSV_CORS_ORIGINS` izin listesi, varsayılan `127.0.0.1` bağlantısı.

### 🏭 Katalog
- `verification_status` alanı: üretici kaynaklı ("sourced") ve tarama amaçlı ("screening") kayıtlar ayrıştırılır; arayüzlerde uyarı gösterilir.
- README'deki "2000+ model" ifadesi gerçek envanterle (434) düzeltildi.

### 🧪 Test ve CI
- 200 test (10 golden örnek: §5.8.2, §5.6.3.2, §5.6.4.2, §5.7.2, Annex C.2.2.2, API 521 Eq 7/10, Part II Eq 1/2).
- Yeni `.github/workflows/ci.yml`: Python testleri, React build, Docker build; release workflow'u test job'ına bağımlı.
- `Dockerfile` eklendi; `requirements.txt` API/test bağımlılıklarını kapsayacak şekilde güncellendi.

## v2.3.6 — API 520/521 Standart Uyumu ve Hesaplama Motoru Düzeltmeleri

### 🔧 Standart Uyum ve Fiziksel Modelleme
- **API 520 Part I Sıvı Düzeltme Faktörleri ($K_p$ ve $K_w$):**
  - API 520 Eq. 30 uyarınca %10'dan farklı aşırı basınçlar için zorunlu $K_p$ kapasite düzeltme faktörü (`calculate_kp`) API 520 Şekil 38 eğrisine göre eklendi.
  - Dengelenmiş körüklü vanalarda sıvı karşı basıncı için $K_w$ katsayısı (`calculate_kw_liquid`) API 520 Şekil 37 eğrisiyle modellendi.
  - `calculate_liquid_relief_area` fonksiyonu geriye dönük uyumluluk korunarak `kp`, `overpressure_pct` ve `valve_type` parametrelerini alacak şekilde güncellendi.
- **API 521 §5.8.10 Akustik Gürültü Verimi ($\eta_a$):**
  - Mekanik kinetik enerjinin %100'ünün sese dönüştüğü varsayımı düzeltildi; API 521 ve Lighthill türbülanslı jet teorisine uygun $\eta_a$ akustik verim modeli entegre edildi.
  - Akustik güç ($W$) ve verim ($\eta_a$) çıktı parametrelerine eklendi, ses seviyesi (SPL) fiziksel standart değer olan 99.1 dB'e getirildi.
- **Gaz/Buhar Subkritik Akışında Asimptotik Limit ($k \to 1.0$):**
  - İzoentropik üs $k \to 1.0$ limitine yaklaştığında $(k - 1)$ paydası kaynaklı sıfıra bölme ve `NaN` hatası analitik limit ($\lim_{k \to 1} \frac{k}{k-1}[1 - r^{(k-1)/k}] = -\ln r$) ile giderildi.
- **Termodinamik Karışım Faz Güvenliği (CoolProp):**
  - Bileşen eşleştirmede `"Water (Steam)"` girdisi `"Water"` olarak normalize edildi.
  - Kay kuralı ile buhar karışımı özelliklerinde, sıcaklığın saf bileşenin kaynama noktasının altında kalması durumunda sıvı $C_p$'sinin buhar karışımını bozması engellendi.

### 🐛 Bug Fixes & Stabiliteler
- **FastAPI Endpoint Hatası:** `/api/v1/thermal-expansion` ve `/api/v1/liquid-relief` endpoint'lerinde `valve_type` aktarımından kaynaklanan 500 Internal Server Error (`TypeError`) düzeltildi.
- **Masaüstü Grafik Çökmesi:** Yüksek karşı basınç durumlarında ($P_{back} > 0.8 P_{set}$) grafiğin eksi basınca inip GUI'yi çökertmesi $P_{min} > P_{back}$ alt sınır korumasıyla engellendi.
- **Yangın Senaryosu:** `FireWettedWorker` varsayılan aşırı basınç oranı API 521'e uygun olarak %21'e ayarlandı.
- **Kod Temizliği:** `core/unit_converter.py` içindeki mükerrer `sqft_to_m2` kaldırıldı; `core/constants.py` içine `PSIA_PER_KPA` sabit eklendi.

### 🧪 Test
- 6 yeni mühendislik ve uçtan uca test (`TestV236Improvements`) eklendi. Toplam test sayısı 185'ten **191**'e yükseltildi, tümü geçiyor.

## v2.3.5 — macOS Grafik Düzeltmesi (PyQt5.QtSvg Build)

### 🐛 Bug Fixes
- macOS'ta "Grafik Göster" açılırken `ImportError: cannot import name 'QtSvg' from 'PyQt5'` düzeltildi
  - Kök neden: `release.yml` macOS build'i `--exclude-module PyQt5.QtSvg` ile PyQt5 QtSvg Python binding'ini paket dışı bırakıyordu; matplotlib Qt5Agg backend'i (`qt_compat._setup_pyqt5plus`) QtSvg'yi import ediyor
  - `.github/workflows/release.yml`: `PyQt5.QtSvg` exclude kaldırıldı, `--hidden-import PyQt5.QtSvg` eklendi (`scripts/build_mac.sh` ile tutarlı)
  - Bu, v2.3.2'deki ilk SIGABRT çökmesinin de asıl kök nedeniydi; v2.3.3'teki global excepthook çökmeyi önleyip gerçek hatayı görünür kıldı

### 🧪 Test
- Test sayısı 185 (değişmedi), tümü geçiyor

## v2.3.4 — Güncelleme Kontrolü SSL Sertifika Düzeltmesi

### 🐛 Bug Fixes
- "Güncelleme kontrolü"nde yanıltıcı "İnternet bağlantısı kontrol edilemedi." hatası düzeltildi
  - Kök neden: macOS'ta Python'un default OpenSSL CA yolu boştu; `ssl.create_default_context()` `CERTIFICATE_VERIFY_FAILED` fırlatıyordu (ağ sorunu değil)
  - `desktop/workers.py`: `_ssl_context()` helper'ı eklendi — `certifi` CA bundle'ını kullanıyor (kaynak ve PyInstaller bundle'ında çalışır)
  - `_format_url_error()`: SSL sertifika hataları artık ayrı ve açıklayıcı mesaj gösteriyor
- `requirements.txt`: `certifi` bağımlılığı eklendi
- `config/psv_desktop.spec`: `certifi` hidden_imports'a eklendi (frozen build'de paketleme garantisi)

### 🧪 Test
- Test sayısı 185 (değişmedi), tümü geçiyor

## v2.3.3 — macOS Çökme Düzeltmesi (Grafik Menüsü)

### 🐛 Bug Fixes
- macOS'ta "Grafik Göster" menüsünden kaynaklanan SIGABRT çökmesi düzeltildi
  - Kök neden: menü slot'unda yakalanmayan Python exception'ı PyQt5'in `qFatal()` → `abort()` çağrısını tetikliyordu
  - `main.py`'ye global `sys.excepthook` eklendi; PyQt5 artık çökmek yerine hatayı log dosyasına yazıp kullanıcıya gösteriyor
- `desktop/app.py`: `show_graph`, `save_state`, `generate_report`, `check_update`, `show_about`, `change_user_pw` slotları try/except + log ile korundu
- `desktop/graph_window.py`: matplotlib import'u ve render hataları log'a yazılıyor; seçili orifis alanı/çalışma noktası artık doğru kaynaktan (`_get_graph_results`) çiziliyor

### 🧪 Test
- Test sayısı 185 (değişmedi), tümü geçiyor

## v2.3.2 — Reaksiyon Kuvveti, Gürültü ve Bakım

### 🔧 Standart Uyum Düzeltmeleri (API 520/521)
- Sıvı tahliye ön boyutlandırma Kd = 0.65 (önceden yanlışlıkla pilot Kd'si 0.80 kullanılıyordu → alan ~%19 eksik)
- Gaz tahliye ön boyutlandırma Kd = 0.975 (önceden 0.99 → alan ~%1.5 eksik)
- Gaz sekmesi barg→psig dönüşümü eklendi (P1 hesaplaması düzeltildi)
- İki-faz kritik basınç oranı (ηc) — API 520 Annex C Eq.C.15 ile hizalı (DIERS örtük çözümüyle doğrulandı)
- İki-faz subkritik kütle akısı (G) — fazladan 1/√ω faktörü kaldırıldı
- Sıvı viskozite düzeltmesi Kv = (0.9935 + 2.878/Re^0.5 + 342.75/Re^1.5)^-1 (API 520 Eq.34)
- Gaz subkritik denkleminden Kb kaldırıldı (API 520'de Kb yalnız kritik akışta)
- Sıvı formülüne Kc (patlama diski düzeltme) parametresi eklendi
- Napier buhar Kn eşiği 1500 psia (önceden 1500 psig); buhar kritik oranı düzeltildi
- Yangın (wetted): yetersiz drenaj/firefighting durumu için 34500 katsayısı (`adequate_drainage`)

### 🛠️ Bakım / Profesyonellik
- `api/main.py` bozuk import/imzalar düzeltildi (artık import edilebilir ve çalışır)
- Hardcode sabitler `core.constants`'a taşındı (735.0, 38.0, 645.16, 14.6959)
- `R_PER_BARA` → `R_PSIA_FT3_LBMOL_R` (geriye dönük alias korundu)
- Sonuçlara "Orifice Loading %" ve Kd/Kc eklendi; PDF raporuna standart referans bölümü eklendi
- Fire environment faktörleri (`ENV_FACTORS`, `get_env_factor`, `calculate_heat_absorption`) eklendi
- README/AGENTS/About sürüm ve test sayısı tutarlı hale getirildi (161 test)

### 🆕 Yeni Modüller / Özellikler
- Reaksiyon kuvveti (`core/reaction_force.py`) — API 520 Part II, gaz + sıvı
- Tahliye gürültü hesabı (`core/noise.py`) — API 521 basitleştirilmiş metodoloji
- Backpressure çalışma limiti uyarıları (konvansiyonel >%50, balanced bellows >%60) ve Kb kırpma notu
- Patlama diski Kc seçeneği (Liquid + Gas sekmeleri ve worker'lar)
- Vendor DB temizliği (`scripts/clean_vendor_db.py`): 24 geçersiz kayıt silindi, Google arama placeholder'ları resmi URL'lerle değiştirildi
- Vendor tasarım tipi filtrelemesi sağlamlaştırıldı (çoklu kategori eşleme)
- CI: Windows + macOS (Apple Silicon/arm64) build'leri; Windows build'inde UPX kaldırıldı ve VERSIONINFO eklendi (AV false-positive azaltma)

## v2.3.0 (2026-06-05)

### ✨ Yeni Özellikler (v2.2.0 → v2.3.0)
- Kb back pressure correction eğrisi (balanced bellows, API 520 Fig 11-4/5)
- Subcooled two-phase flow (API 520 Section 5.8 omega metodu)
- API 521 fire environment faktörleri (10 kategori)
- Piping basınç düşümü kontrolü (API 520 Part II)
- Pilot operated valve sizing (API 520 Section 7)
- Dinamik Birim Sistemi (SI / USC geçiş)
- Napier Buhar Sizing (Kn + Ksh katsayıları)
- Alt-Soğutulmuş İki Fazlı Flashing (API 520 C.2.3)
- Alternatif/Kontrol Hesaplama (Buhar + 2-faz)
- FastAPI REST API (17 endpoint, Pydantic v2 modelleri)
- React frontend (Ant Design, 4 hesaplama formu)

### 🔧 İyileştirmeler (v2.2.0 → v2.3.0)
- Zero-dependency embedding (PolyKin/psvpy → pure Python)
- pytest migration (unittest → pytest)
- Password hashing (PBKDF2-HMAC-SHA256 + salt)
- Versiyon tek kaynağı (`core.__version__`)
- PyInstaller .spec + NSIS script + macOS DMG build

### 🐛 Bug Fixes (Phase 0)
- `desktop/workers.py:97`: Yangın back pressure sabit 14.7 → kullanıcı girişi
- `core/two_phase.py`: Function-body import'lar top-level taşındı
- `core/kb_coefficient.py`: Pilot valve Kb=1.0 (API 520 §7)
- `core/gas_relief.py`: k=1.0 için ZeroDivisionError
- `desktop/auth.py`: Düz SHA-256 → PBKDF2
- `desktop/workers.py`: Yapay 300ms gecikmeler kaldırıldı

### 🏗️ Mimari (Phase 1)
- `core/models.py`: Paylaşılan Pydantic v2 modelleri (11 input modeli)
- `api/main.py`: Local modeller → `core.models` import
- `core/piping.py`: Sonic velocity + Mach number kontrolü
- `web_app.py`: Fire→Gas routing button (Aktar ve Hesapla)

### 🧪 Test (Phase 2)
- Test sayısı: 88 → 177 (+56 yeni test)
- Pilot Kd override tests (gas + liquid)
- Sonic velocity / Mach number tests
- Shared Pydantic model validation tests
- Valve types (pilot gas/liquid area) tests
- Piping edge cases (outlet rule, Darcy laminar/turbulent/zero)
- Units (pint wrapper) tests
- Fire scenarios heat absorption shape tests
- Advanced sizing (Ksh interpolation, Kn range) tests

### 📦 Build Sistemi
- macOS: `scripts/build_mac.sh` (PyInstaller + hdiutil dmg)
- Windows: `scripts/build_win.bat` (PyInstaller + NSIS installer)
- CI/CD: `.github/workflows/release.yml` (Windows + macOS)
- Versiyon: tüm dosyalar `core.__version__` sabitinden okur

---

## v2.3.0.0 (Initial Release)
- İlk sürüm — temel PSV hesaplamaları (API 520/521)
- PyQt5 desktop uygulaması
- Streamlit web uygulaması
- CoolProp termodinamik özellik veritabanı
- Vendor kataloğu (PSV üreticileri)
