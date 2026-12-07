const { withDangerousMod, withEntitlementsPlist, withInfoPlist, withXcodeProject } = require('expo/config-plugins');
const fs = require('node:fs/promises');
const path = require('node:path');

async function installNativeRenderer(projectRoot) {
  const widgetRoot = path.dirname(require.resolve('expo-widgets/package.json', { paths: [projectRoot] }));
  const destination = path.join(widgetRoot, 'ios', 'Widgets', 'WidgetLiveActivity.swift');
  const source = path.join(projectRoot, 'native', 'WidgetLiveActivity.swift');
  const packageInfo = JSON.parse(await fs.readFile(path.join(widgetRoot, 'package.json'), 'utf8'));
  if (!packageInfo.version.startsWith('57.')) throw new Error('Native Live Activity override requires Expo Widgets SDK 57');
  // Rename a fresh file so pnpm's dependency-store hard links are not modified.
  await fs.copyFile(source, `${destination}.mephisto-temp`);
  await fs.rename(`${destination}.mephisto-temp`, destination);
}

// ActivityKit already carries the complete analysis payload. Native rendering
// avoids shared layout storage and lets Personal Teams install the widget.
module.exports = function withNativeLiveActivity(config) {
  config = withEntitlementsPlist(config, mod => {
    delete mod.modResults['aps-environment'];
    delete mod.modResults['com.apple.security.application-groups'];
    return mod;
  });
  config = withInfoPlist(config, mod => {
    delete mod.modResults.ExpoWidgetsAppGroupIdentifier;
    mod.modResults.ExpoWidgets_EnablePushNotifications = false;
    return mod;
  });
  const extensions = config.extra?.eas?.build?.experimental?.ios?.appExtensions ?? [];
  for (const extension of extensions) {
    if (extension.targetName === 'ExpoWidgetsTarget') extension.entitlements = {};
  }
  config = withDangerousMod(config, ['ios', async mod => {
    await installNativeRenderer(mod.modRequest.projectRoot);
    return mod;
  }]);
  return withXcodeProject(config, async mod => {
    const targetRoot = path.join(mod.modRequest.platformProjectRoot, 'ExpoWidgetsTarget');
    const plist = require('@expo/plist').default;
    const infoPath = path.join(targetRoot, 'Info.plist');
    const info = plist.parse(await fs.readFile(infoPath, 'utf8'));
    delete info.ExpoWidgetsAppGroupIdentifier;
    await fs.writeFile(infoPath, plist.build(info));
    await fs.writeFile(path.join(targetRoot, 'ExpoWidgetsTarget.entitlements'), plist.build({}));
    return mod;
  });
};

module.exports.installNativeRenderer = installNativeRenderer;
