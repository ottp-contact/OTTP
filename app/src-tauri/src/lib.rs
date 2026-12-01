//! Application Desktop souveraine : le webview charge le même build statique que la version Web
//! (`dist/`), base SQLite scellée et manifeste compris. Aucun plugin réseau, aucune commande
//! exposée : les données sont lues en local par sql.js dans le webview.

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .run(tauri::generate_context!())
        .expect("erreur au démarrage de l'application OTTP");
}
