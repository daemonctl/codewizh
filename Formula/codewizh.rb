class Codewizh < Formula
  desc "Local code intelligence and change impact analysis"
  homepage "https://daemonctl.github.io/codewizh/"
  version "1.0.0"
  license "MIT"
  preserve_rpath

  on_macos do
    url "https://github.com/daemonctl/codewizh/releases/download/v1.0.0/codewizh-1.0.0-macos-arm64.tar.gz"
    sha256 "0ed27d4bde4c68d876f7cf019aee6d3f02115d6122c3e288df9e74b7af240a59"
    depends_on arch: :arm64
    depends_on macos: :ventura
  end

  on_linux do
    if Hardware::CPU.arm?
      url "https://github.com/daemonctl/codewizh/releases/download/v1.0.0/codewizh-1.0.0-linux-arm64.tar.gz"
      sha256 "dfa62c83dd8f07084ab148da407513334236ac05fe8a0be0ae0819091fc33059"
    else
      url "https://github.com/daemonctl/codewizh/releases/download/v1.0.0/codewizh-1.0.0-linux-amd64.tar.gz"
      sha256 "0b202d19da69da5a9df380fc496a127ae285fe5f3be9d22746172d0fe0fc4e7b"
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
