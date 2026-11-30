class Codewizh < Formula
  desc "Local code intelligence and change impact analysis"
  homepage "https://daemonctl.github.io/codewizh/"
  version "2.1.1"
  license "MIT"
  preserve_rpath

  on_macos do
    url "https://github.com/daemonctl/codewizh/releases/download/v2.1.1/codewizh-2.1.1-macos-arm64.tar.gz"
    sha256 "ba754a991bc64262934c8961164c207a03453bcc1188ab59e471fb9e69e93c1f"
    depends_on arch: :arm64
    depends_on macos: :ventura
  end

  on_linux do
    if Hardware::CPU.arm?
      url "https://github.com/daemonctl/codewizh/releases/download/v2.1.1/codewizh-2.1.1-linux-arm64.tar.gz"
      sha256 "9c2fadb515902d0b4dcf41b883a58ee0fe22a1626ab04814c9f5d8928914e049"
    else
      url "https://github.com/daemonctl/codewizh/releases/download/v2.1.1/codewizh-2.1.1-linux-amd64.tar.gz"
      sha256 "46e37e1dc04bb33cc2de93c885d93bab7fc4403fab7b4d02ac8dbe7d859b0a91"
    end
  end

  def install
    libexec.install "bin", "python"
    if OS.mac?
      # The vendored libraries refer to one another through @loader_path. Their own
      # install names must also remain relocatable in both short and long brew prefixes.
      Dir.glob("#{libexec}/python/**/*.dylib", File::FNM_DOTMATCH).each do |file|
        next if File.symlink?(file)

        id = Utils.safe_popen_read("/usr/bin/otool", "-D", file).lines[1]&.strip
        next if id.nil? || id.start_with?("@rpath/")

        system "/usr/bin/install_name_tool", "-id", "@rpath/#{File.basename(id)}", file
        system "/usr/bin/codesign", "--force", "--sign", "-", file
      end
    end
    bin.install_symlink libexec/"bin/codewizh"
  end

  test do
    assert_equal version.to_s, shell_output("#{bin}/codewizh --version").strip
    (testpath/"example.py").write "def greet():\n    return 1\n\ndef welcome():\n    return greet()\n"
    system bin/"codewizh", "index"
    assert_match "example.py:4", shell_output("#{bin}/codewizh callers greet")
  end
end
