// Compile SFCs for Vue's client renderer while retaining the existing Node test
// runtime. The component test supplies a small in-memory host, not a DOM shim.
export default {
 name: 'vue-host',
 viteEnvironment: 'client',
 setup() { return { teardown() {} } }
}
