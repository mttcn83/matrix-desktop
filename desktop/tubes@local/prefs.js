import {ExtensionPreferences} from 'resource:///org/gnome/Shell/Extensions/js/extensions/prefs.js';
import {fillWindow} from './preferences.js';

export default class MatrixPreferences extends ExtensionPreferences {
    fillPreferencesWindow(window) {
        fillWindow(window,this.getSettings());
    }
}
