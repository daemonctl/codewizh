class Codewizh < Formula
  desc "Local code intelligence and change impact analysis"
  homepage "https://daemonctl.github.io/codewizh/"
  version "2.1.5"
  license "MIT"
  preserve_rpath

  on_macos do
    url "https://github.com/daemonctl/codewizh/releases/download/v2.1.5/codewizh-2.1.5-macos-arm64.tar.gz"
    sha256 "319d4a914cbeabea4b6b16c8611e2119df18aa4d8c46af457bc19429dcc8600d"
    depends_on arch: :arm64
    depends_on macos: :ventura
  end

  on_linux do
    if Hardware::CPU.arm?
      url "https://github.com/daemonctl/codewizh/releases/download/v2.1.5/codewizh-2.1.5-linux-arm64.tar.gz"
      sha256 "5a2ac118df95aea356ef708f61b7cb1eb1cbc166bd43b1d56b1c79cfb3ad7e4f"
    else
      url "https://github.com/daemonctl/codewizh/releases/download/v2.1.5/codewizh-2.1.5-linux-amd64.tar.gz"
      sha256 "686028859017d6c100bf36ac6d730d4a399f9e9cdc817d36bf47a6e03c0399b1"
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
