class Codewizh < Formula
  desc "Local code intelligence and change impact analysis"
  homepage "https://daemonctl.github.io/codewizh/"
  version "2.1.3"
  license "MIT"
  preserve_rpath

  on_macos do
    url "https://github.com/daemonctl/codewizh/releases/download/v2.1.3/codewizh-2.1.3-macos-arm64.tar.gz"
    sha256 "5c2ebe3039fccd1d31cc05d527ca662fe3b8927856d8dfc5fc6a3b2717badc75"
    depends_on arch: :arm64
    depends_on macos: :ventura
  end

  on_linux do
    if Hardware::CPU.arm?
      url "https://github.com/daemonctl/codewizh/releases/download/v2.1.3/codewizh-2.1.3-linux-arm64.tar.gz"
      sha256 "235a07d86f6b7491bdebb6a177cf2e04a5ea116b37199f4e3351d52bcd59e7e8"
    else
      url "https://github.com/daemonctl/codewizh/releases/download/v2.1.3/codewizh-2.1.3-linux-amd64.tar.gz"
      sha256 "12cbe33ca81a11bae055b6225780816d82d826933b7f7f4d1a674ab210bc44c1"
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
