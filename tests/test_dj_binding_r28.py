"""Exercise the exact HA identity helper in an isolated registry/state fixture.
Real HA runtime integration is not claimed by this extraction test.
"""
import ast,unittest
from pathlib import Path
from types import SimpleNamespace as S
from copy import deepcopy
source=Path(__file__).resolve().parents[1]/'custom_components/lightcadence/catalog.py'
tree=ast.parse(source.read_text());func=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='validate_dj_member_bindings');ctx={'visible_light_bindings':lambda hass:hass.bindings};exec(compile(ast.Module(body=[func],type_ignores=[]),str(source),'exec'),ctx);validate=ctx[func.name]
class Binding(unittest.TestCase):
 def setUp(self):self.hass=S(bindings={'a':'light.a','b':'light.b'},states={'light.a':S(state='on'),'light.b':S(state='off')});self.body={'op':'dj_members','action':'add','devices':['a','b'],'expected_bindings':{'a':'light.a','b':'light.b'},'request_id':'fixture'}
 def test_valid_exact_binding_stripped(self):self.assertEqual(validate(self.hass,self.body),{k:v for k,v in self.body.items() if k!='expected_bindings'});self.assertIn('expected_bindings',self.body)
 def test_changed_registry_hidden_and_unavailable(self):
  for change in (lambda h:h.bindings.update(a='light.rebound'),lambda h:h.bindings.pop('a'),lambda h:h.states.pop('light.a'),lambda h:setattr(h.states['light.a'],'state','unknown'),lambda h:setattr(h.states['light.a'],'state','unavailable')):
   h=deepcopy(self.hass);change(h)
   with self.assertRaises(ValueError):validate(h,self.body)
 def test_missing_extra_duplicate_and_malformed(self):
  for body in (self.body|{'expected_bindings':None},self.body|{'expected_bindings':{'a':'light.a'}},self.body|{'devices':['a','a']},self.body|{'devices':[{'a':'light.a'}]},self.body|{'expected_bindings':{'a':None,'b':'light.b'}},self.body|{'expected_bindings':{'a':'light.a','b':'light.b','c':'light.c'}}):
   with self.assertRaises(ValueError):validate(self.hass,body)
 def test_remove_after_registry_change_is_not_rebound(self):
  self.hass.bindings.clear();body={k:v for k,v in self.body.items() if k!='expected_bindings'};body['action']='remove';self.assertIs(validate(self.hass,body),body)
if __name__=='__main__':unittest.main(verbosity=2)
