"""A reversible visual comparison with a preserved Base benchmark."""
from pathlib import Path
import unittest
from src.dashboard.visual_identity import THEMES,DEFAULT_THEME,theme_styles,theme_variables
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
  self.assertEqual(theme_styles(css,'Base'),css+theme_variables('Base'))
  self.assertEqual(THEMES['Base']['palette'][0],'#7255a5')
  self.assertEqual(THEMES['Base']['paper'],'#fcfaf7')
 def test_petrol_preview_recolors_the_loading_graph_without_changing_motion(self):
  css=(ROOT/'src/dashboard/style.css').read_text();preview=theme_styles(css,DEFAULT_THEME)
  self.assertEqual(DEFAULT_THEME,'Petrolio e salvia')
  self.assertIn('%23125e68',preview);self.assertNotIn('%237255a5',preview)
  self.assertIn('@media (prefers-reduced-motion:reduce)',preview)
  self.assertIn('repeatCount%3D%22indefinite%22',preview)
 def test_body_and_action_text_have_readable_contrast_in_both_palettes(self):
  for name,theme in THEMES.items():
   for text in ('ink','muted','accent','accent2'):
    self.assertGreaterEqual(contrast(theme[text],theme['paper']),4.5,(name,text))
   self.assertGreaterEqual(contrast(theme['accent'],'#ffffff'),4.5,name)

if __name__=='__main__':unittest.main()
