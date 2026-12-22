/* Bridge between Chrome Remote Desktop and PipeWire < 1.2: the host loads libpipewire-0.3.so.0 and gives up on the
 * WHOLE microphone if a single function is missing. Before 1.2 pw_core_get_registry was an inline of the headers, never
 * exported. This library adds that one and passes everything else to the system's libpipewire (linked by full path).
 * Installed only in Chrome Remote Desktop's own folder (its RUNPATH is $ORIGIN): no other program sees it.
 * The structs are the public, frozen ABI of spa/utils/hook.h and pipewire/core.h (PW_VERSION_CORE_METHODS 0). */
#include <stddef.h>
#include <stdint.h>

struct spa_callbacks { const void *funcs; void *data; };
struct spa_interface { const char *type; uint32_t version; struct spa_callbacks cb; };
struct core_methods {
	uint32_t version;
	void *add_listener, *hello, *sync, *pong, *error;
	void *(*get_registry)(void *object, uint32_t version, size_t user_data_size);
};

void *pw_core_get_registry(void *core, uint32_t version, size_t user_data_size)
{
	struct spa_interface *i = core;
	const struct core_methods *m = i ? i->cb.funcs : NULL;
	return m && m->get_registry ? m->get_registry(i->cb.data, version, user_data_size) : NULL;
}
