class Codewizh < Formula
  desc "Local code intelligence and change impact analysis"
  homepage "https://daemonctl.github.io/codewizh/"
  version "1.0.1"
  license "MIT"
  preserve_rpath

  on_macos do
    url "https://github.com/daemonctl/codewizh/releases/download/v1.0.1/codewizh-1.0.1-macos-arm64.tar.gz"
    sha256 "50bb55d5d0b3232422834a63376e2cd1cc7a1d74f8ad667bac356619b051099c"
    depends_on arch: :arm64
    depends_on macos: :ventura
  end

  on_linux do
    if Hardware::CPU.arm?
      url "https://github.com/daemonctl/codewizh/releases/download/v1.0.1/codewizh-1.0.1-linux-arm64.tar.gz"
      sha256 "8d598291804f3e8e8b9aff55e3d369314057c24c483fd97c2bb5cbdc5423f565"
    else
      url "https://github.com/daemonctl/codewizh/releases/download/v1.0.1/codewizh-1.0.1-linux-amd64.tar.gz"
      sha256 "a564c0034104608c98b95d10c87aed7ed9fa287049a3415b9c6f0c8c608caa07"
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
