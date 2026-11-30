(() => {
  "use strict";
  // English copy is the fallback for new release entries until a translation is available.
  const messages = {
    "Reuse the project index from source subdirectories": "Kaynak alt klasörlerinden aynı proje indeksini kullanma",
    "Relative Express imports link routes to handlers and related Supertest cases": "Göreli Express içe aktarımlarında rotayı işleyiciye ve ilgili Supertest testine bağlama",
    "Source subdirectory reused the existing SQLite index": "Kaynak alt klasöründe mevcut SQLite indeksi kullanıldı",
    "Express 5.1.0 handler and Supertest case matched their source lines": "Express 5.1.0 işleyicisi ve ilgili Supertest testi kaynak satırlarıyla eşleşti",
    "exact worktree, Git repository or ZIP archive (default: nearest indexed project)": "çalışma dizini, Git deposu veya ZIP arşivi (varsayılan olarak en yakın indekslenmiş proje)",
    "Project commands work inside .codewizh and detect moved index directories": "Komutlar .codewizh içinden projeyi bulur ve taşınmış indeks klasörlerini algılar",
    "Project root selection and recovery after moving an index to Trash": "Proje kökünün seçimi ve indeks Çöp Sepeti’ne taşındıktan sonra kurtarma doğrulandı",
    "Open .codewizh/index.sqlite3 in your project. The index_path field shows the active SQLite file.": "Projenizdeki .codewizh/index.sqlite3 dosyasını açın. index_path alanı kullanılan SQLite dosyasını gösterir.",
    "Active SQLite database in the project and migration of existing indexes": "Proje içinde etkin SQLite veritabanı ve mevcut indeksin taşınması",
    "Project SQLite database opened and checked": "Projedeki SQLite dosyası açıldı ve bütünlüğü doğrulandı",
    "1,002 files indexed and reused": "1.002 dosya indekslendi ve yeniden kullanıldı",
    "Locate the index": "İndeks dosyasını bulun",
    "Read index_path for the full SQLite path. The project folder .codewizh contains a short guide.": "SQLite dosyasının tam yolunu index_path alanında görebilirsiniz. Projedeki .codewizh klasöründe kısa bir açıklama bulunur.",
    "Project folder and exact SQLite path from index or status": "Projede .codewizh klasörü ve index veya status çıktısında SQLite dosyasının tam yolu",
    "Project folder and private SQLite path verified": "Proje klasörü ve kullanıcıya özel SQLite dosyasının yolu doğrulandı",
    "Copy {0}": "Kopyala · {0}",
    "Copied {0}.": "Kopyalandı · {0}.",
    "{0} help": "{0} komutu için yardım",
    "{0} command": "{0} komut",
    "{0} commands": "{0} komut",
    "What changed in {0}?": "{0} sürümünde neler değişti?",
    "This release adds no new top-level commands or global options compared with {0}.": "{0} sürümüne göre yeni bir ana komut veya genel seçenek eklenmedi.",
    "The guide for {0} could not load. The tagged README is available.": "{0} rehberi yüklenemedi. Bu sürümün README belgesini açabilirsiniz.",
    "Skip to content": "İçeriğe geç",
    "CodeWizh home": "CodeWizh ana sayfası",
    "Main": "Ana menü",
    "Command guide": "Komut rehberi",
    "Install": "Kurulum",
    "Releases": "Sürümler",
    "Site language": "Site dili",
    "Recommended release": "Önerilen sürüm",
    "First public release": "İlk herkese açık sürüm",
    "Install CodeWizh": "CodeWizh’i kurun",
    "See where": "Bir değişiklik",
    "your code": "hangi koda",
    "leads.": "dokunur?",
    "Follow an HTTP route through the functions it calls. Find the tests that touch the same code. CodeWizh builds a searchable graph on your machine, with a source line behind each connection.": "Bir HTTP rotasından başlayıp çağırdığı fonksiyonlara ve o kodu sınayan testlere ulaşın. CodeWizh bu ilişkileri makinenizde indeksler ve her bağlantının hangi kaynak satırından geldiğini gösterir.",
    "Download the CLI": "Komut satırı aracını indir",
    "Explore the commands": "Komutları incele",
    "Repository map": "Depo haritası",
    "Select a symbol to inspect its source.": "Tanımlandığı kaynak satırını görmek için bir simge seçin.",
    "Local by design": "Bilgisayarınızda çalışır",
    "Index once in SQLite. Query offline and refresh the index after edits.": "Kodu SQLite ile bir kez indeksleyin. Çevrimdışı sorgulayabilir ve değişikliklerden sonra indeksi güncelleyebilirsiniz.",
    "Ten languages": "On programlama dili",
    "Explore Python, Go, Java, JavaScript, TypeScript, C#, Kotlin, Rust, C and C++.": "Python, Go, Java, JavaScript, TypeScript, C#, Kotlin, Rust, C ve C++ kodunu inceleyebilirsiniz.",
    "Works with your agent": "Kodlama ajanınızla çalışır",
    "Connect Claude Code or Codex to the same index through MCP.": "Claude Code veya Codex’i MCP üzerinden aynı indekse bağlayın.",
    "Try a query.": "Bir sorgu deneyin.",
    "Explore the Go example from the CodeWizh repository. Switch queries to see the results returned by the v1.0.0 CLI.": "CodeWizh deposundaki Go örneğini inceleyin. v1.0.0 komut satırı aracının verdiği sonuçları görmek için sorgular arasında geçiş yapın.",
    "Example queries": "Örnek sorgular",
    "Route path": "Çağrı yolu",
    "Callers": "Çağıranlar",
    "Tests": "Testler",
    "Copy the query command": "Sorgu komutunu kopyala",
    "Copy": "Kopyala",
    "To reproduce this result, open {0} in a local checkout, run {1}, then run the query.": "Bu sonucu kendi makinenizde görmek için depodaki {0} dizinini açın. Önce {1} komutunu, ardından sorguyu çalıştırın.",
    "Get CodeWizh.": "CodeWizh’i indirin.",
    "Download the archive and its checksum for your system. The CLI, language workers and PDF support come in the package.": "Sisteminize uygun arşivi ve SHA-256 dosyasını indirin. Paket, komut satırı aracını, dil çözümleyicilerini ve PDF desteğini içerir.",
    "Download version": "İndirilecek sürüm",
    "Install and verify the CLI": "Komut satırı aracını kurun ve doğrulayın",
    "Download macOS Apple Silicon archive": "macOS Apple Silicon arşivini indir",
    "Download": "İndir",
    "macOS Apple Silicon SHA-256 checksum": "macOS Apple Silicon için SHA-256 özeti",
    "Intel or AMD · x86-64": "Intel veya AMD · x86-64",
    "Download Linux x86-64 archive": "Linux x86-64 arşivini indir",
    "Linux x86-64 SHA-256 checksum": "Linux x86-64 için SHA-256 özeti",
    "Download Linux ARM64 archive": "Linux ARM64 arşivini indir",
    "Linux ARM64 SHA-256 checksum": "Linux ARM64 için SHA-256 özeti",
    "Both Linux packages require glibc 2.28 or later.": "Her iki Linux paketi için de glibc 2.28 veya üzeri gerekir.",
    "Install the CLI.": "Komut satırı aracını kurun.",
    "For a new installation, use the recommended release. To pin the shell or pip installation to a specific version, select its number below.": "İlk kurulumda önerilen sürümü kullanın. Kabuk betiğiyle veya pip ile belirli bir sürümü kurmak için aşağıdan sürüm numarasını seçin.",
    "Install version": "Kurulacak sürüm",
    "Download packages manually": "Paketleri elle indir",
    "After installation, run {0}. Inside a project, {1} connects Claude Code and Codex.": "Kurulumdan sonra {0} komutunu çalıştırın. Proje dizininde {1} komutu Claude Code ve Codex bağlantılarını kurar.",
    "Shell installer": "Kabuk betiğiyle kurulum",
    "Shell installer command": "Kabuk betiğiyle kurulum komutu",
    "Inspect the installer": "Kurulum betiğini incele",
    "The installer checks the archive’s SHA-256 and sets up {0}. Open a new terminal after the first install. {1}.": "Kurucu arşivin SHA-256 özetini doğrular ve {0} çalıştırıcısını kurar. İlk kurulumdan sonra yeni bir terminal açın. {1}.",
    "Homebrew installation commands": "Homebrew kurulum komutları",
    "Homebrew verifies the release archive. Run {0} to confirm the installed version.": "Homebrew sürüm arşivini doğrular. Kurulan sürümü görmek için {0} komutunu çalıştırın.",
    "Homebrew installs the recommended version. Use the shell installer, pip or a manual download to install this exact version.": "Homebrew önerilen sürümü kurar. Seçtiğiniz belirli sürüm için kabuk betiğini, pip’i veya arşivi kullanın.",
    "pip installation command": "pip kurulum komutu",
    "View the pinned wheels": "Sürümü sabitlenmiş wheel paketlerini incele",
    "Run in a Python virtual environment. pip selects the wheel for your platform, verifies its SHA-256 and installs PDF support. {0}.": "Komutu bir Python sanal ortamında çalıştırın. pip, platformunuza uygun wheel paketini seçer, SHA-256 özetini doğrular ve PDF desteğini kurar. {0}.",
    "Manual archive installation": "Arşivden elle kurulum",
    "Download the archive and its matching SHA-256 file. From that folder, run the commands for your system.": "Arşivi ve ona ait SHA-256 dosyasını aynı klasöre indirin. Ardından o klasörde sisteminize uygun komutları çalıştırın.",
    "macOS installation commands": "macOS kurulum komutları",
    "Linux x86-64 installation commands": "Linux x86-64 kurulum komutları",
    "Linux ARM64 installation commands": "Linux ARM64 kurulum komutları",
    "Update an existing installation": "Mevcut kurulumu güncelleme",
    "For a shell install, rerun the shell command above with your original prefix and bin directory. Homebrew installs the recommended version. In a Python virtual environment, pip can upgrade to the version selected above.": "Kabuk betiğiyle kurduysanız ilk kurulumdaki hedef dizin ve çalıştırıcı diziniyle aynı komutu yeniden çalıştırın. Homebrew önerilen sürümü kurar. Python sanal ortamında pip ile yukarıda seçtiğiniz sürüme geçebilirsiniz.",
    "Update CodeWizh with Homebrew": "CodeWizh’i Homebrew ile güncelle",
    "Upgrade the selected pip package": "Seçilen pip paketini güncelle",
    "After upgrading, run {0} in your project. Run {1} if you use Claude Code or Codex. In these releases, {2} removes the current project’s agent registrations.": "Güncellemeden sonra proje dizininde {0} komutunu çalıştırın. Claude Code veya Codex kullanıyorsanız {1} komutunu da çalıştırın. Bu sürümlerde {2} komutu, projenin ajan bağlantılarını kaldırır.",
    "Find your local index": "Yerel indeksin konumu",
    "Run these commands from your project root. If the output includes {0}, it gives the full path to the active SQLite file.": "Bu komutları projenizin kök dizininde çalıştırın. Çıktıda {0} alanı varsa etkin SQLite dosyasının tam yolunu burada görebilirsiniz.",
    "With the default settings, this release stores its SQLite file inside the project’s .codewizh/ directory.": "Bu sürüm, varsayılan ayarlarla SQLite dosyasını projenin .codewizh/ dizininde saklar.",
    "This release uses ~/.local/state/codewizh/ by default. An absolute XDG_STATE_HOME changes the location to $XDG_STATE_HOME/codewizh/.": "Bu sürüm varsayılan olarak ~/.local/state/codewizh/ dizinini kullanır. XDG_STATE_HOME mutlak bir yolsa indeks $XDG_STATE_HOME/codewizh/ altında bulunur.",
    "Build and check the project index": "Projenin indeksini oluştur ve denetle",
    "Compare the four release lines": "Dört sürüm serisini karşılaştır",
    "The original v2 engines used {0} inside the checkout. {1}.": "İlk v2 sürümleri proje dizininin içinde {0} klasörünü kullanıyordu. {1}.",
    "Find your first caller": "Fonksiyonu kimin çağırdığını bulun",
    "Run this in the same terminal. It indexes a small example and finds the function calling {0}.": "Aynı terminalde bu komutları çalıştırın. Küçük bir örnek indekslenir ve {0} fonksiyonunu kimin çağırdığı bulunur.",
    "First query commands": "İlk sorgu komutları",
    "The result includes {0}.": "Sonuçta {0} satırını göreceksiniz.",
    "Command guide.": "Komut rehberi.",
    "Choose your release and a task. Each example explains what to run and what to look for.": "Sürümünüzü ve yapmak istediğiniz işi seçin. Her örnekte hangi komutu çalıştıracağınızı ve çıktıda ne arayacağınızı görebilirsiniz.",
    "CodeWizh version": "CodeWizh sürümü",
    "Guide tasks": "Rehberdeki görevler",
    "Choose a task": "Bir görev seçin",
    "Task": "Görev",
    "command reference in the README": "README’deki komut listesine",
    "For examples from the published CLI, visit the {0} or run {1}.": "Yayımlanan sürümün kullanım örnekleri için {0} bakın veya {1} komutunu çalıştırın.",
    "Release history.": "Sürüm geçmişi.",
    "Compare the features shipped in each release. Open the package checks to see what ran on each platform and inspect the verification report.": "Her sürümün özelliklerini karşılaştırın. Hangi kontrollerin hangi platformlarda çalıştığını görmek için paket testlerini açın ve doğrulama raporunu inceleyin.",
    "Earlier v2 milestones": "v2 geliştirme geçmişi",
    "These milestones show when features first appeared. Where a maintenance package is available, its link opens the matching command guide.": "Her özelliğin ilk kez hangi sürüme eklendiğini burada görebilirsiniz. Bakım paketi sunulan serilerde bağlantı, ilgili sürümün komut rehberini açar.",
    "Earlier engine": "İlk sürüm",
    "What arrived in this line": "Bu seride eklenenler",
    "Maintenance guide": "Bakım sürümü rehberi",
    "What arrived": "Eklenen özellik",
    "Compare two Git revisions and trace a change to affected APIs and tests.": "İki Git revizyonunu karşılaştırın ve değişiklikten etkilenebilecek API’leri ve testleri bulun.",
    "Review the last commit": "Son commit’i inceleyin",
    "Run in a checkout with at least two commits. Open the resulting HTML file in your browser.": "Komutu en az iki commit içeren bir depoda çalıştırın. Oluşan HTML dosyasını tarayıcınızda açın.",
    "Resume a review, focus on one HTTP route and see which changed lines ran in CI.": "İncelemeyi kaldığınız yerden sürdürün, bir HTTP rotasına odaklanın ve değişen satırların hangilerinin CI’da çalıştığını görün.",
    "Focus on one route": "Tek bir rotaya odaklanın",
    "Replace the example route with a route in your checkout. Rerun the review to continue its saved progress.": "Örnek rotayı deponuzdaki bir rotayla değiştirin. Kaydedilen incelemeye devam etmek için komutu tekrar çalıştırın.",
    "Review one route": "Bir rotayı incele",
    "Check an API change against the consumer revision deployed in each environment.": "API değişikliğini her ortamda dağıtılmış olan tüketici sürümüne göre denetleyin.",
    "Historical milestone": "Geçmiş sürüm",
    "Pin an engine per project, record deployments and compare recommended tests with observed results.": "Motor sürümünü proje bazında sabitleyin, dağıtımları kaydedin ve önerilen testleri çalıştırılanlarla karşılaştırın.",
    "Where each version stores its index": "Sürümlere göre indeks konumu",
    "Release": "Sürüm",
    "Included features": "Özellikler",
    "Package tests": "Paket testleri",
    "Incremental SQLite indexing with adapters for ten languages": "On dil için artımlı SQLite indeksleme",
    "HTTP routes, call paths, change impact and related tests with source locations": "Kaynak satırlarıyla HTTP rotaları, çağrı yolları, değişiklik etkisi ve ilgili testler",
    "HTML and PDF reports from a saved query": "Kaydedilmiş sorgudan HTML ve PDF raporları",
    "Local MCP integration for Claude Code and Codex": "Claude Code ve Codex için yerel MCP bağlantısı",
    "Pull request impact reviews from the CLI and GitHub Actions": "Komut satırı ve GitHub Actions üzerinden PR etki analizi",
    "Changed-line coverage linked to a tested revision": "Değişen satırların test kapsamını sınanan Git revizyonuyla eşleştirme",
    "Checks and evidence": "Kontroller ve sonuçlar",
    "Checked on each platform": "Her platformda yapılan kontroller",
    "Signed installer check": "Kurulum imzasının doğrulanması",
    "CLI version": "Komut satırı aracının sürümü",
    "Language workers and PDF renderer available": "Dil çözümleyicilerinin ve PDF oluşturucunun kullanılabilirliği",
    "Indexed symbol and source line": "İndekslenen simge ve kaynak satırı",
    "pip installation, dependency check and caller at its source line": "pip ile kurulum, bağımlılık denetimi ve çağıran fonksiyonun kaynak satırı",
    "PR review across two commits": "İki commit arasında PR incelemesi",
    "Verification report (JSON)": "Doğrulama raporu (JSON)",
    "Shell, Homebrew and pip each passed on all three platforms. Every installation resolved a caller, generated a PDF and configured both agent clients.": "Kabuk betiği, Homebrew ve pip kurulumları üç platformda da başarılı oldu. Her kurulumda çağıran fonksiyon bulundu, PDF üretildi ve iki ajan istemcisinin bağlantısı kuruldu.",
    "Published archive SHA-256": "Yayımlanan arşivin SHA-256 özeti",
    "CLI version 1.0.0": "Komut satırı aracı sürümü 1.0.0",
    "Python caller at greeting.py:4": "greeting.py dosyasının 4. satırında çağıran Python fonksiyonu",
    "JavaScript and Java symbol lookup": "JavaScript ve Java simgelerini bulma",
    "Three-hop Go HTTP route": "Go HTTP rotasında üç adımlı çağrı zinciri",
    "Related Go test discovery": "İlgili Go testini bulma",
    "HTML and PDF exports": "HTML ve PDF çıktıları",
    "Claude Code and Codex MCP configuration files": "Claude Code ve Codex için MCP yapılandırma dosyaları",
    "Resources": "Kaynaklar",
    "Documentation": "Belgeler",
    "Issues": "Sorun bildirimleri",
    "MIT License": "MIT Lisansı",
    "Developer": "Geliştirici",
    "Contact Korhan Hergüner on LinkedIn": "LinkedIn üzerinden Korhan Hergüner’e ulaşın",
    "Contact on LinkedIn": "LinkedIn’den ulaşın",
    "Find HTTP routes and their handler locations.": "HTTP rotalarını ve istekleri karşılayan fonksiyonların kaynak konumlarını bulur.",
    "Follow the calls made by a function.": "Bir fonksiyonun yaptığı çağrıları izler.",
    "Find the functions that call a symbol.": "Bir simgeyi çağıran fonksiyonları bulur.",
    "List symbol changes recorded by the last indexing pass.": "Son indekslemede kaydedilen simge değişikliklerini listeler.",
    "Collect source locations and relationships around a symbol.": "Bir simgeyle ilişkili kaynak satırlarını ve bağlantıları toplar.",
    "Check the CLI, language workers and PDF renderer.": "Komut satırı aracını, dil çözümleyicilerini ve PDF oluşturucuyu denetler.",
    "Gather code evidence for a symbol or route in one query.": "Bir simge veya rotayla ilgili kaynakları tek sorguda toplar.",
    "Locate a named declaration in the index.": "Adı verilen tanımı indekste bulur.",
    "Follow dependencies that could be affected by a change.": "Değişiklikten etkilenebilecek bağımlılıkları izler.",
    "Build or refresh the local code index.": "Yerel kod indeksini oluşturur veya günceller.",
    "Serve the local index to an MCP client over standard input and output.": "Yerel indeksi standart girdi ve çıktı üzerinden bir MCP istemcisine sunar.",
    "Find a chain of calls between two symbols.": "İki simge arasındaki çağrı zincirini bulur.",
    "Export evidence from a configured multi-service workspace.": "Birden çok servis içeren çalışma alanındaki analiz sonuçlarını dışa aktarır.",
    "Render a saved query result as a shareable file.": "Kaydedilmiş sorgu sonucunu paylaşılabilir bir dosyaya dönüştürür.",
    "Register CodeWizh with coding agents for the current project.": "Geçerli proje için CodeWizh’i kodlama ajanlarına bağlar.",
    "Inspect the index and check whether source files have changed.": "İndeksi inceler ve kaynak dosyalarının değişip değişmediğini denetler.",
    "Find tests linked to a source file or symbol.": "Bir kaynak dosyası veya simgeyle ilişkili testleri bulur.",
    "Remove the project's CodeWizh agent registrations.": "CodeWizh’in bu projedeki ajan bağlantılarını kaldırır.",
    "Watch the project and refresh its index after edits.": "Projeyi izler ve dosyalar değiştiğinde indeksi günceller.",
    "Explain a connection with source locations for each step.": "Bir bağlantının her adımını ilgili kaynak satırıyla açıklar.",
    "worktree, Git repository or ZIP archive": "Çalışma dizini, Git deposu veya ZIP arşivi",
    "opaque project/tenant scope": "Projeyi veya müşteriyi ayıran kapsam kimliği",
    "directory for isolated SQLite databases": "Ayrı SQLite veritabanlarının saklandığı dizin",
    "show program's version number and exit": "Programın sürüm numarasını gösterir ve çıkar",
    "customer-local workspace TOML manifest": "Yerel çalışma alanını tanımlayan TOML dosyası",
    "First query": "İlk sorgu",
    "Install the CLI, then follow these steps in one terminal. The example needs Git and a network connection only for the clone.": "Komut satırı aracını kurduktan sonra bu adımları aynı terminalde izleyin. Git ve internet bağlantısı yalnızca örnek depoyu klonlarken gerekir.",
    "Run your first query": "İlk sorgunuzu çalıştırın",
    "Check your version": "Sürümünüzü kontrol edin",
    "The number printed should match the release selected above.": "Çıktıdaki sürüm numarası yukarıda seçtiğiniz sürümle eşleşmelidir.",
    "Check the installation": "Kurulumu kontrol edin",
    "Inspect the language workers and check whether PDF rendering is available.": "Dil çözümleyicilerini ve PDF oluşturucunun hazır olup olmadığını denetleyin.",
    "Open the example project": "Örnek projeyi açın",
    "Run this once in a directory where you want to keep the demo. It opens the small Go project from this release.": "Komutu örneği saklamak istediğiniz dizinde bir kez çalıştırın. Seçtiğiniz sürümdeki küçük Go projesi açılır.",
    "Build the index": "İndeksi oluşturun",
    "Run this inside the example, or in the root of your own project. Run it again after editing source files.": "Komutu örnek dizinde veya kendi projenizin kökünde çalıştırın. Kaynak dosyalarını değiştirdikten sonra tekrarlayın.",
    "In the Go example, the result names ReadStore in store.go.": "Go örneğinin sonucunda store.go dosyasındaki ReadStore fonksiyonunu göreceksiniz.",
    "Routes and tests": "Rotalar ve testler",
    "Start in the indexed examples/records directory from First query. In your own project, use its route, symbol and source filename.": "İlk sorguda indekslediğiniz examples/records dizininden başlayın. Kendi projenizdeki rota, simge ve kaynak dosyası adlarını kullanabilirsiniz.",
    "Trace a route to its tests": "Bir rotadan ilgili testlere ulaşın",
    "Find the route": "Rotayı bulun",
    "Locate the registration of GET /records in http.go.": "GET /records rotasının http.go dosyasında nerede tanımlandığını bulun.",
    "Trace the call chain": "Çağrı zincirini izleyin",
    "Follow the route through WriteRecords and ReadStore to Clean. Each hop includes a source location.": "WriteRecords ve ReadStore üzerinden Clean fonksiyonuna ulaşın. Her adımda kaynak konumu gösterilir.",
    "Find a related test": "İlgili testi bulun",
    "Use the source filename to find TestReadStore in store_test.go.": "Kaynak dosyasının adını kullanarak store_test.go içindeki TestReadStore testini bulun.",
    "Compare a PR": "PR karşılaştırması",
    "Use a full Git checkout of your own PR branch with its target ref available locally. Replace origin/main if your PR targets another branch.": "PR dalınızı tam geçmişiyle açın. Hedef dalın referansı yerel deponuzda bulunmalıdır. PR başka bir dalı hedefliyorsa örnekteki origin/main değerini değiştirin.",
    "Compare a pull request": "Bir PR’ı karşılaştırın",
    "List the changed files": "Değişen dosyaları listeleyin",
    "Git shows the files changed on your branch since it diverged from the target.": "Git, dalınızın hedef daldan ayrıldığı noktadan bu yana değişen dosyaları gösterir.",
    "Index the base and head": "Başlangıç ve son revizyonu indeksleyin",
    "Run these together in order. CodeWizh records the symbol changes between the two snapshots.": "Komutları sırayla çalıştırın. CodeWizh iki revizyon arasındaki simge değişikliklerini kaydeder.",
    "Read the symbol changes": "Simge değişikliklerini inceleyin",
    "Inspect added, removed and modified symbols before running another index. An empty list means no indexed symbol change was recorded.": "Yeni bir indeksleme başlatmadan eklenen, kaldırılan ve değiştirilen simgeleri inceleyin. Liste boşsa indekste bir simge değişikliği kaydedilmemiştir.",
    "Export reports": "Raporları dışa aktarın",
    "Start in the indexed examples/records directory. Save the query once, then render the same result in each available format.": "İndekslenmiş examples/records dizininden başlayın. Sorguyu bir kez kaydedip aynı sonucu farklı biçimlerde dışa aktarın.",
    "Share a query as a report": "Bir sorguyu rapor olarak paylaşın",
    "Save the evidence": "Sorgu sonucunu kaydedin",
    "In the indexed Go example, save the route and its source locations in one JSON file.": "Go örneğinde rotayı ve ilgili kaynak konumlarını tek bir JSON dosyasına kaydedin.",
    "Create an HTML report": "HTML raporu oluşturun",
    "Open records.html in a browser to inspect or share the saved evidence.": "Kaydedilen sonucu incelemek veya paylaşmak için records.html dosyasını tarayıcınızda açın.",
    "Create a PDF report": "PDF raporu oluşturun",
    "Write a printable copy of the same snapshot to records.pdf. The published standalone package includes the renderer.": "Aynı sonucun yazdırılabilir kopyasını records.pdf dosyasına kaydedin. Yayımlanan bağımsız paket PDF oluşturucuyu içerir.",
    "Connect an agent": "Ajan bağlantısı",
    "Run setup in the project you want the agent to explore. Session updates refresh its local index while the agent is connected.": "Ajanın inceleyeceği projede kurulum komutunu çalıştırın. Oturum güncellemeleri açıkken ajan bağlı kaldığı sürece yerel indeks güncellenir.",
    "Connect Claude Code or Codex": "Claude Code veya Codex’i bağlayın",
    "Connect both clients": "İki istemciyi de bağlayın",
    "Create the project registrations in .mcp.json and .codex/config.toml. Use claude or codex alone to register just that client.": "Proje bağlantıları .mcp.json ve .codex/config.toml dosyalarına yazılır. Tek istemci için yalnızca claude veya codex seçin.",
    "Ask your agent": "Ajanınıza sorun",
    "Reopen this project in Claude Code or Codex, then paste this prompt into the client. The example uses the Go project.": "Projeyi Claude Code veya Codex’te yeniden açıp bu isteği yapıştırın. İstek, örnek Go projesine göre hazırlanmıştır.",
    "Use CodeWizh to trace GET /records to Clean. Show each source line and the related test.": "CodeWizh ile GET /records rotasından Clean fonksiyonuna giden çağrıları izle. Her adımın kaynak satırını ve ilgili testi göster.",
    "allow a workspace to index services under this additional directory": "Çalışma alanının bu ek dizindeki servisleri indekslemesine izin verir",
    "Link JUnit test results to the exact revision that CI tested.": "JUnit test sonuçlarını CI’da sınanan commit ile eşleştirir.",
    "Compare two Git revisions and identify affected code and tests.": "İki Git revizyonunu karşılaştırıp etkilenen kodu ve testleri belirler.",
    "Review the two revisions": "İki revizyonu inceleyin",
    "Use the common ancestor as the base and the checked-out PR commit as the head.": "Ortak atayı başlangıç revizyonu, açık PR dalındaki commit’i son revizyon olarak kullanın.",
    "Save the review": "İncelemeyi kaydedin",
    "Create a standalone HTML review to share with a reviewer.": "Kod incelemesini paylaşmak için tek dosyalık bir HTML raporu oluşturun.",
    "Bind measured line coverage to a tested commit.": "Ölçülen satır kapsamını test edilen commit ile eşleştirir.",
    "Command reference": "Komut listesi",
    "Look up a command": "Bir komut arayın",
    "Search by command or purpose. Copy a help command to see its arguments for this release.": "Ada veya amaca göre arayın. Seçtiğiniz sürümün parametrelerini görmek için ilgili yardım komutunu kopyalayın.",
    "the example query": "Örnek sorgu",
    "the command": "Komut",
    "the agent prompt": "Ajan isteği",
    "Copied": "Kopyalandı",
    "Selected": "Seçildi",
    "Text selected. Use your device’s Copy command.": "Metin seçildi. Cihazınızın kopyalama komutunu kullanın.",
    "Search commands": "Komutlarda ara",
    "e.g. callers, route, tests": "Örn. callers, rota, test",
    "No matching commands. Try a different word.": "Eşleşen komut bulunamadı. Başka bir sözcük deneyin.",
    "Browse all published versions": "Yayımlanan tüm sürümleri inceleyin"
  };

  const supported = ["en", "tr"];
  const preferenceKey = "codewizh.site.language";
  const query = new URLSearchParams(location.search);
  let saved;
  try { saved = localStorage.getItem(preferenceKey); } catch { /* Storage is optional. */ }
  const preferred = (navigator.languages || [navigator.language])
    .map(code => code.toLowerCase().split("-")[0]).find(code => supported.includes(code));
  const lang = [query.get("lang"), saved, preferred, "en"].find(code => supported.includes(code));
  const turkish = lang === "tr";
  function text(source) {
    if (!turkish || typeof source !== "string") return source;
    if (Object.hasOwn(messages, source)) return messages[source];
    // Release numbers, checks and commit IDs come from the signed catalog.
    const patterns = [
      [/^(?:Latest stable|Recommended) \((v[^)]+)\)$/, "Önerilen sürüm ($1)"],
      [/^(v[\w.-]+) commands$/, "$1 komutları"],
      [/^(v[\w.-]+) \(prerelease\)$/, "$1 (ön sürüm)"],
      [/^Stable · (.+)$/, "Kararlı · $1"], [/^Prerelease · (.+)$/, "Ön sürüm · $1"],
      [/^· (\d+) checks passed$/, "· $1 kontrol başarılı"],
      [/^(\d+) of (\d+) platforms passed$/, "$2 platformdan $1 tanesinde başarılı"],
      [/^Tested source ([0-9a-f]+)$/, "Test edilen kaynak $1"]
    ];
    for (const [pattern, result] of patterns) if (pattern.test(source)) return source.replace(pattern, result);
    return source;
  }

  const compact = value => value.trim().replace(/\s+/g, " ");
  function translateElement(element) {
    for (const attr of ["aria-label", "data-label", "title"]) {
      if (element.hasAttribute(attr)) element.setAttribute(attr, text(element.getAttribute(attr)));
    }
    if (element.matches("code,pre,script,style,noscript,.site-languages a")) return;
    const parts = Array.from(element.childNodes);
    const inline = Array.from(element.children);
    for (const child of inline) translateElement(child);
    if (element.tagName === "P" && inline.length) {
      // Keep link destinations, IDs and executable examples intact when Turkish changes word order.
      let next = 0;
      const template = compact(parts.map(node => node.nodeType === Node.ELEMENT_NODE
        ? "{" + next++ + "}" : node.textContent).join(""));
      if (Object.hasOwn(messages, template)) {
        const translated = text(template).split(/(\{\d+\})/).filter(Boolean);
        element.replaceChildren(...translated.map(part => /^\{\d+\}$/.test(part)
          ? inline[Number(part.slice(1, -1))] : document.createTextNode(part)));
        return;
      }
    }
    for (const part of parts) {
      if (part.nodeType !== Node.TEXT_NODE) continue;
      const key = compact(part.textContent);
      const translation = text(key);
      if (key !== translation) {
        part.textContent = part.textContent.replace(/^(\s*)[\s\S]*?(\s*)$/, (_, before, after) => before + translation + after);
      }
    }
  }

  const switcher = document.querySelector(".site-languages");
  function updateLinks() {
    for (const link of switcher.querySelectorAll("a")) {
      const url = new URL(location.href);
      url.searchParams.set("lang", link.hreflang);
      const task = document.getElementById("guide-task")?.value;
      if (task && (task !== "start" || url.hash === "#commands")) {
        url.searchParams.set("task", task);
        if (!url.hash) url.hash = "commands";
      } else if (task) {
        url.searchParams.delete("task");
      }
      link.href = url.href;
      if (link.hreflang === lang) link.setAttribute("aria-current","true");
      else link.removeAttribute("aria-current");
    }
    for (const link of document.querySelectorAll("#version-history a[href*='?version=']")) {
      const url = new URL(link.href);
      url.searchParams.set("lang", lang);
      link.href = url.href;
    }
  }
  document.documentElement.lang = lang;
  if (turkish) {
    document.title = "CodeWizh — Yerel kod analizi";
    document.querySelector('meta[name="description"]').content = "HTTP rotalarını, çağıran fonksiyonları ve ilgili testleri kendi makinenizde inceleyin. macOS ve Linux kurulumlarını ve sürüme özel komutları keşfedin.";
    translateElement(document.body);
  }
  // A shared language link applies to this visit. Only an explicit choice changes the preference.
  switcher.addEventListener("click", event => {
    const link = event.target.closest("a[hreflang]");
    if (link) {
      updateLinks();
      try { localStorage.setItem(preferenceKey, link.hreflang); } catch { /* Private browsing. */ }
    }
  });
  window.addEventListener("hashchange", updateLinks);
  window.CodeWizhSite = {lang, text, updateLinks};
  updateLinks();
})();
