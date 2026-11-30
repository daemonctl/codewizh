class Codewizh < Formula
  desc "Local code intelligence and change impact analysis"
  homepage "https://daemonctl.github.io/codewizh/"
  version "2.1.4"
  license "MIT"
  preserve_rpath

  on_macos do
    url "https://github.com/daemonctl/codewizh/releases/download/v2.1.4/codewizh-2.1.4-macos-arm64.tar.gz"
    sha256 "9f689bd9d10427185397784e6372a4531cb81f28021e73a8540cdc31459a5237"
    depends_on arch: :arm64
    depends_on macos: :ventura
  end

  on_linux do
    if Hardware::CPU.arm?
      url "https://github.com/daemonctl/codewizh/releases/download/v2.1.4/codewizh-2.1.4-linux-arm64.tar.gz"
      sha256 "c5129f4c4f83e2ddf98b47ad885bc05d5ffc93b1e8aa908d99e9d07f6964a1da"
    else
      url "https://github.com/daemonctl/codewizh/releases/download/v2.1.4/codewizh-2.1.4-linux-amd64.tar.gz"
      sha256 "4dc7684b88f0ec0a071517cee44d5ec9189b4e65d914902db196181d0c935ec5"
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
