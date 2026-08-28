from setuptools import find_packages, setup


setup(
    name="ai-music-library-agent",
    version="0.9.0",
    description="Natural-language AI music catalog agent with strict multidimensional matching, REST, and MCP",
    packages=find_packages(),
    package_data={"music_agent": ["data/*.json", "assets/audio/*", "web/*"]},
    include_package_data=True,
    python_requires=">=3.9",
)
