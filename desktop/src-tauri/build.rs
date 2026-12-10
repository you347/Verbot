fn main() {
    tauri_build::try_build(
        tauri_build::Attributes::new().app_manifest(
            tauri_build::AppManifest::new().commands(&[
                "pet_dispatch",
                "pet_report_safe_zones",
                "pet_move_to",
                "pet_set_visible",
                "pet_report_hit_regions",
                "pet_get_diagnostics",
                "pet_set_size_ratio",
                "desktop_notify",
                "open_in_explorer",
                "open_preview_window",
            ]),
        ),
    )
    .expect("failed to run tauri-build");
}
