/* xmcmenu: Xfce panel plugin button for the XMC10 launcher.
 *
 * A single "MENU" button on the panel. Clicking it toggles the
 * launcher window: if the launcher is running (pidfile in
 * $XDG_RUNTIME_DIR/xmc-launcher.pid) it receives SIGUSR1 to
 * show/hide itself, otherwise it is started from
 * ~/xmc-launcher/launcher.py.
 *
 * Build:
 *   gcc -shared -fPIC -o libxmcmenu.so xmcmenu.c \
 *       $(pkg-config --cflags --libs libxfce4panel-2.0)
 * Install:
 *   libxmcmenu.so -> $(libdir)/xfce4/panel/plugins/
 *   xmcmenu.desktop -> $(datadir)/xfce4/panel/plugins/
 * Then add "MENU" from Panel Preferences > Items > Add.
 */
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <unistd.h>

#include <libxfce4panel/libxfce4panel.h>

static gchar *
pidfile_path(void)
{
    const gchar *runtime = g_getenv("XDG_RUNTIME_DIR");
    if (runtime != NULL && runtime[0] != '\0')
        return g_build_filename(runtime, "xmc-launcher.pid", NULL);
    return g_build_filename(g_get_home_dir(), ".cache",
                            "xmc-launcher.pid", NULL);
}

/* TRUE if the launcher process is alive and was signalled. */
static gboolean
signal_launcher(void)
{
    gchar *path = pidfile_path();
    gchar *contents = NULL;
    gboolean done = FALSE;

    if (g_file_get_contents(path, &contents, NULL, NULL)) {
        long pid = strtol(contents, NULL, 10);
        if (pid > 1 && kill((pid_t) pid, SIGUSR1) == 0)
            done = TRUE;
        g_free(contents);
    }
    g_free(path);
    return done;
}

static void
start_launcher(void)
{
    gchar *script = g_build_filename(g_get_home_dir(), "xmc-launcher",
                                     "launcher.py", NULL);
    gchar *argv[] = { "python3", script, NULL };
    GError *error = NULL;

    if (!g_spawn_async(g_get_home_dir(), argv, NULL,
                       G_SPAWN_SEARCH_PATH | G_SPAWN_DO_NOT_REAP_CHILD,
                       NULL, NULL, NULL, &error)) {
        g_warning("xmcmenu: failed to start launcher: %s",
                  error ? error->message : "unknown error");
        g_clear_error(&error);
    }
    g_free(script);
}

static void
button_clicked(GtkWidget *button, gpointer user_data)
{
    (void) button;
    (void) user_data;
    if (!signal_launcher())
        start_launcher();
}

static void
construct(XfcePanelPlugin *plugin)
{
    GtkWidget *button = xfce_panel_create_button();
    GtkWidget *label = gtk_label_new("MENU");

    gtk_container_add(GTK_CONTAINER(button), label);
    gtk_widget_set_tooltip_text(button, "MENU");
    gtk_container_add(GTK_CONTAINER(plugin), button);
    xfce_panel_plugin_add_action_widget(plugin, button);
    xfce_panel_plugin_set_small(plugin, TRUE);
    g_signal_connect(button, "clicked",
                     G_CALLBACK(button_clicked), NULL);
    gtk_widget_show_all(GTK_WIDGET(plugin));
}

XFCE_PANEL_PLUGIN_REGISTER(construct)
