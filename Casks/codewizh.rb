cask "codewizh" do
  version "1.0.0"
  arch arm: "arm64", intel: "amd64"

  on_macos do
    sha256 "0ed27d4bde4c68d876f7cf019aee6d3f02115d6122c3e288df9e74b7af240a59"
    url "https://github.com/daemonctl/codewizh/releases/download/v#{version}/codewizh-#{version}-macos-arm64.tar.gz"
    depends_on arch: :arm64
    depends_on macos: ">= :ventura"
    binary "codewizh-#{version}-macos-arm64/bin/codewizh"
  end

  on_linux do
    sha256 arm:   "dfa62c83dd8f07084ab148da407513334236ac05fe8a0be0ae0819091fc33059",
           intel: "0b202d19da69da5a9df380fc496a127ae285fe5f3be9d22746172d0fe0fc4e7b"
    url "https://github.com/daemonctl/codewizh/releases/download/v#{version}/codewizh-#{version}-linux-#{arch}.tar.gz"
    binary "codewizh-#{version}-linux-#{arch}/bin/codewizh"
  end

  name "CodeWizh"
  desc "Local code intelligence and change impact analysis"
  homepage "https://daemonctl.github.io/codewizh/"
end
