use std::env;
use std::ffi::OsString;
use std::fs::{self, OpenOptions};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::process::Command;

use serde_json::{Map, Value};

const PATHS: &[(&str, &str)] = &[
    ("checkpoint", "UNFSLOP_CHECKPOINT"),
    ("adapter", "UNFSLOP_ADAPTER"),
    ("catalog", "UNFSLOP_LIBRARY_DATA"),
    ("source-root", "UNFSLOP_SOURCE_ROOT"),
    ("python", "UNFSLOP_PYTHON"),
    ("model", "UNFSLOP_MODEL"),
    ("media-root", "UNFSLOP_MEDIA_ROOT"),
    ("index-root", "UNFSLOP_INDEX_ROOT"),
];

#[derive(Default)]
pub(crate) struct Settings {
    paths: Map<String, Value>,
    use_environment: bool,
}

fn environment(key: &str) -> Option<OsString> {
    env::var_os(key).filter(|value| !value.is_empty())
}

pub(crate) fn config_path() -> Option<PathBuf> {
    environment("UNFSLOP_CONFIG")
        .map(PathBuf::from)
        .or_else(|| {
            let home = if cfg!(windows) { "USERPROFILE" } else { "HOME" };
            environment(home).map(|path| PathBuf::from(path).join(".unfuckin-slop/config.json"))
        })
}

impl Settings {
    pub(crate) fn read() -> Result<Self, String> {
        let mut settings = Self {
            use_environment: true,
            ..Self::default()
        };
        let Some(path) = config_path() else {
            return Ok(settings);
        };
        let contents = match fs::read_to_string(&path) {
            Ok(contents) => contents,
            Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(settings),
            Err(error) => {
                return Err(format!(
                    "Cannot read settings at {}: {error}",
                    path.display()
                ))
            }
        };
        settings.paths = serde_json::from_str(&contents).map_err(|error| {
            format!(
                "Invalid settings at {}: {error}. Run unfslop setup again.",
                path.display()
            )
        })?;
        for (key, value) in &settings.paths {
            if !PATHS.iter().any(|(allowed, _)| key == allowed)
                || !value
                    .as_str()
                    .is_some_and(|value| Path::new(value).is_absolute())
            {
                return Err(format!(
                    "Invalid setting {key} in {}. Run unfslop setup again.",
                    path.display()
                ));
            }
        }
        Ok(settings)
    }

    pub(crate) fn from_args(args: &[String]) -> Result<Self, String> {
        let mut settings = Self::default();
        let cwd = env::current_dir().map_err(|error| error.to_string())?;
        for pair in args.chunks(2) {
            let flag = pair[0].strip_prefix("--").unwrap_or("");
            if !PATHS.iter().any(|(allowed, _)| flag == *allowed) {
                return Err(format!("Unknown setup option: {}", pair[0]));
            }
            let value = pair
                .get(1)
                .filter(|value| !value.is_empty() && !value.starts_with("--"))
                .ok_or_else(|| format!("--{flag} needs a path"))?;
            let path = cwd.join(value);
            if (flag == "python" && !path.is_file()) || (flag != "python" && !path.is_dir()) {
                return Err(format!("--{flag} does not exist at {}", path.display()));
            }
            if settings
                .paths
                .insert(flag.to_owned(), path.to_string_lossy().as_ref().into())
                .is_some()
            {
                return Err(format!("Specify --{flag} once"));
            }
        }
        if let Some(checkpoint) = settings.path("checkpoint") {
            let bundle = Path::new(checkpoint)
                .parent()
                .and_then(Path::parent)
                .ok_or(
                    "Specify a training step directory inside the bundle's checkpoints directory",
                )?
                .to_path_buf();
            settings
                .paths
                .entry("catalog".to_owned())
                .or_insert_with(|| bundle.join("catalog").to_string_lossy().as_ref().into());
            if !settings.paths.contains_key("source-root") {
                let beside_checkpoint = bundle.join("sources");
                let catalog_sources =
                    Path::new(settings.path("catalog").expect("catalog default inserted"))
                        .join("sources");
                let sources = if beside_checkpoint.is_dir() || !catalog_sources.is_dir() {
                    beside_checkpoint
                } else {
                    catalog_sources
                };
                settings.paths.insert(
                    "source-root".to_owned(),
                    sources.to_string_lossy().as_ref().into(),
                );
            }
        } else if settings.path("catalog").is_none() {
            return Err("Pass --catalog DIRECTORY or --checkpoint STEP, or use --check".into());
        }
        if !settings.paths.contains_key("adapter") {
            if let Some(adapter) = environment("UNFSLOP_ADAPTER").map(|value| cwd.join(value)) {
                settings
                    .paths
                    .insert("adapter".to_owned(), adapter.to_string_lossy().as_ref().into());
            }
        }
        if !settings.paths.contains_key("python") {
            let venv_python = if cfg!(windows) {
                "Scripts/python.exe"
            } else {
                "bin/python"
            };
            if let Some(python) = environment("UNFSLOP_PYTHON")
                .map(|value| cwd.join(value))
                .or_else(|| environment("VIRTUAL_ENV").map(|root| cwd.join(root).join(venv_python)))
                .filter(|path| path.is_file())
            {
                settings.paths.insert(
                    "python".to_owned(),
                    python.to_string_lossy().as_ref().into(),
                );
            }
        }
        Ok(settings)
    }

    fn path(&self, key: &str) -> Option<&str> {
        self.paths.get(key).and_then(Value::as_str)
    }

    fn value(&self, key: &str, variable: &str) -> Option<OsString> {
        self.use_environment
            .then(|| environment(variable))
            .flatten()
            .or_else(|| self.path(key).map(Into::into))
    }

    pub(crate) fn command(&self, checkpoint_sources: bool) -> Command {
        let python = self
            .value("python", "UNFSLOP_PYTHON")
            .unwrap_or_else(|| if cfg!(windows) { "python" } else { "python3" }.into());
        let mut command = Command::new(python);
        for &(key, variable) in PATHS {
            if key == "python"
                || (key == "source-root"
                    && !checkpoint_sources
                    && self.path("checkpoint").is_some())
            {
                continue;
            }
            if let Some(value) = self.value(key, variable) {
                command.env(variable, value);
            } else {
                command.env_remove(variable);
            }
        }
        command
    }

    pub(crate) fn save(&self, path: &Path) -> Result<(), String> {
        let write = || -> io::Result<()> {
            if let Some(parent) = path.parent().filter(|part| !part.as_os_str().is_empty()) {
                fs::create_dir_all(parent)?;
            }
            let temporary = path.with_extension(format!("{}.tmp", std::process::id()));
            let mut file = OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(&temporary)?;
            let result = (|| {
                serde_json::to_writer_pretty(&mut file, &self.paths)?;
                file.write_all(b"\n")?;
                file.sync_all()?;
                drop(file);
                fs::rename(&temporary, path)
            })();
            if result.is_err() {
                let _ = fs::remove_file(&temporary);
            }
            result
        };
        write().map_err(|error| {
            format!(
                "Cannot save private settings at {}: {error}",
                path.display()
            )
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn setup_passes_the_retrieval_adapter_to_python() {
        let args = ["--catalog", ".", "--adapter", "."].map(String::from);
        let settings = Settings::from_args(&args).unwrap();
        let adapter = Path::new(settings.path("adapter").unwrap());
        assert!(adapter.is_absolute());
        assert!(settings.path("checkpoint").is_none());

        let command = settings.command(false);
        assert!(command.get_envs().any(|(key, value)| {
            key == "UNFSLOP_ADAPTER" && value == Some(adapter.as_os_str())
        }));
    }
}
