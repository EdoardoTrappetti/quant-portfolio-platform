"""A reversible visual comparison with a preserved Base benchmark."""
from pathlib import Path
import unittest
from src.dashboard.visual_identity import THEMES,DEFAULT_THEME,theme_styles,theme_variables,native_theme_styles
ROOT=Path(__file__).resolve().parents[1]

def contrast(a,b):
 def lum(color):
  values=[int(color[i:i+2],16)/255 for i in (1,3,5)]
  values=[x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4 for x in values]
  return sum(x*w for x,w in zip(values,(.2126,.7152,.0722)))
 x,y=sorted((lum(a),lum(b)));return (y+.05)/(x+.05)

class AppearanceTests(unittest.TestCase):
 def test_base_preserves_the_existing_css_and_chart_palette(self):
  css=(ROOT/'src/dashboard/style.css').read_text()
  self.assertEqual(theme_styles(css,'Base'),css+native_theme_styles('Base')+theme_variables('Base'))
  self.assertEqual(THEMES['Base']['palette'][0],'#7255a5')
  self.assertEqual(THEMES['Base']['paper'],'#fcfaf7')
 def test_petrol_preview_recolors_the_loading_graph_without_changing_motion(self):
  css=(ROOT/'src/dashboard/style.css').read_text();preview=theme_styles(css,DEFAULT_THEME)
  self.assertEqual(DEFAULT_THEME,'Petrolio e salvia')
  self.assertIn('%23145b70',preview);self.assertNotIn('%237255a5',preview)
  self.assertIn('@media (prefers-reduced-motion:reduce)',preview)
  self.assertIn('repeatCount%3D%22indefinite%22',preview)
 def test_body_and_action_text_have_readable_contrast_in_both_palettes(self):
  for name,theme in THEMES.items():
   for text in ('ink','muted','accent','accent2'):
    self.assertGreaterEqual(contrast(theme[text],theme['paper']),4.5,(name,text))
   self.assertGreaterEqual(contrast(theme['accent'],'#ffffff'),4.5,name)

 def test_native_default_and_form_controls_share_petrol_and_base_can_restore_violet(self):
  import tomllib
  config=tomllib.loads((ROOT/'.streamlit/config.toml').read_text())
  self.assertEqual(config['theme']['primaryColor'],THEMES[DEFAULT_THEME]['accent'])
  self.assertEqual(config['theme']['textColor'],THEMES[DEFAULT_THEME]['ink'])
  self.assertIn('[data-testid^="stBaseButton-primary"]',native_theme_styles(DEFAULT_THEME))
  self.assertIn('#eef4f5',native_theme_styles(DEFAULT_THEME))
  self.assertIn('#f1ebf4',native_theme_styles('Base'))
 def test_hero_text_remains_readable_on_both_ends_of_the_petrol_gradient(self):
  for background in ('#123e4e','#1b596b'):
   for foreground in ('#fffdf9','#b4d2c4','#b8d0bc','#f0f3ef','#e0eae5'):
    self.assertGreaterEqual(contrast(foreground,background),4.5,(foreground,background))

if __name__=='__main__':unittest.main()
