class Codewizh < Formula
  desc "Local code intelligence and change impact analysis"
  homepage "https://daemonctl.github.io/codewizh/"
  version "2.3.1"
  license "MIT"
  preserve_rpath

  on_macos do
    url "https://github.com/daemonctl/codewizh/releases/download/v2.3.1/codewizh-2.3.1-macos-arm64.tar.gz"
    sha256 "5f0b34d14e4b44271516788a6d3c8d88d9fb93e02b4de3e12f1f79b464c8bd44"
    depends_on arch: :arm64
    depends_on macos: :ventura
  end

  on_linux do
    if Hardware::CPU.arm?
      url "https://github.com/daemonctl/codewizh/releases/download/v2.3.1/codewizh-2.3.1-linux-arm64.tar.gz"
      sha256 "2c7072cb46ea798bde692e97d07cb634bf9c2305f3ec49a259ea591e722d5725"
    else
      url "https://github.com/daemonctl/codewizh/releases/download/v2.3.1/codewizh-2.3.1-linux-amd64.tar.gz"
      sha256 "a5f14f911e185f7bab1673c8573495cbe447919e2401da8dbc54b4d3b1f5dd37"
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
