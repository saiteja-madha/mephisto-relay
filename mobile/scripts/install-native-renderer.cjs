const path = require('node:path');
const { installNativeRenderer } = require('../plugins/with-native-live-activity.cjs');

installNativeRenderer(path.resolve(__dirname, '..')).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
